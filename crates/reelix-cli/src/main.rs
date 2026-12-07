use anyhow::{Context, Result};
use clap::{Parser, Subcommand};
use indicatif::{ProgressBar, ProgressStyle};
use reelix_core::{Config, Project, ProjectKind};
use std::path::{Path, PathBuf};

mod preview;

#[derive(Parser)]
#[command(
    name = "reelix",
    version,
    about = "Local-first 9:16 Shorts studio for the Intel iGPU"
)]
struct Cli {
    /// Project root (defaults to the current directory).
    #[arg(long, global = true, default_value = ".")]
    root: PathBuf,
    #[command(subcommand)]
    cmd: Cmd,
}

#[derive(Subcommand)]
enum Cmd {
    /// Check the machine: GPU, FFmpeg/QSV, Python brain, data, disk.
    Doctor,
    /// Make a Short from a topic or a script.
    Make {
        /// Topic, or a path to a script file with --script.
        input: String,
        /// finance | essay | facts | auto
        #[arg(long = "type", default_value = "auto")]
        kind: String,
        #[arg(long)]
        style: Option<String>,
        #[arg(long)]
        fps: Option<u32>,
        /// Skip the review gates.
        #[arg(long)]
        no_gates: bool,
        /// Plan only: research, script and storyboard, no render.
        #[arg(long)]
        dry_run: bool,
    },
    /// Render an existing project directory.
    Render {
        project: PathBuf,
        /// Render 5 seconds as a preview.
        #[arg(long)]
        preview: bool,
    },
    /// Batch-make Shorts from a topics file (one topic per line).
    Queue {
        file: PathBuf,
        #[arg(long)]
        out: Option<PathBuf>,
    },
    /// Audition the available TTS voices.
    Voices {
        /// Synthesize the same line with the 4 candidate voices.
        #[arg(long)]
        audition: bool,
    },
    /// Start the local llama.cpp server (needed for essay/facts scripts).
    Llm {
        /// Extra arguments passed to llama-server.
        #[arg(trailing_var_arg = true, allow_hyphen_values = true)]
        extra: Vec<String>,
    },
    /// Show a review gate (script | storyboard | final) for an existing project.
    Preview {
        project: PathBuf,
        #[arg(long, default_value = "storyboard")]
        gate: String,
        #[arg(long)]
        no_open: bool,
        /// Fixed port (0 = pick a free one).
        #[arg(long, default_value = "0")]
        port: u16,
    },
}

fn main() -> Result<()> {
    let cli = Cli::parse();
    let root = cli.root;
    match cli.cmd {
        Cmd::Doctor => doctor(&root),
        Cmd::Make {
            input,
            kind,
            style,
            fps,
            no_gates,
            dry_run,
        } => make(&root, &input, &kind, style, fps, no_gates, dry_run, None),
        Cmd::Render { project, preview } => render(&root, &project, preview),
        Cmd::Queue { file, out } => queue(&root, &file, out),
        Cmd::Voices { audition } => {
            let brain = reelix_bridge::Brain::new(&root);
            let extra: Vec<&str> = if audition { vec!["--audition"] } else { vec![] };
            let out = brain.run("voices", &root, &extra)?;
            println!("{}", serde_json::to_string_pretty(&out)?);
            Ok(())
        }
        Cmd::Llm { extra } => llm(&root, &extra),
        Cmd::Preview {
            project,
            gate,
            no_open,
            port,
        } => {
            let approved = preview::run(&project, &gate, !no_open, port)?;
            println!(
                "gate {gate}: {}",
                if approved { "approved" } else { "rejected" }
            );
            Ok(())
        }
    }
}

fn config(root: &Path) -> Result<Config> {
    Config::load(&root.join("reelix.toml"))
}

fn doctor(root: &Path) -> Result<()> {
    println!("Reelix doctor  ({})", root.display());
    let cfg = config(root)?;

    match reelix_render::probe_gpu() {
        Ok(info) => println!("  [ok]   GPU       {info}"),
        Err(e) => println!("  [fail] GPU       {e}"),
    }

    match std::process::Command::new("ffmpeg")
        .arg("-version")
        .output()
    {
        Ok(out) => {
            let text = String::from_utf8_lossy(&out.stdout);
            let first = text.lines().next().unwrap_or("ffmpeg").to_string();
            let encoders = std::process::Command::new("ffmpeg")
                .args(["-hide_banner", "-encoders"])
                .output()
                .map(|o| String::from_utf8_lossy(&o.stdout).into_owned())
                .unwrap_or_default();
            let qsv = encoders.contains("h264_qsv");
            println!(
                "  [{}] FFmpeg    {}",
                if qsv { "ok" } else { "warn" },
                first
            );
            println!(
                "  [{}] QSV       {}",
                if qsv { "ok" } else { "warn" },
                if qsv {
                    "h264_qsv available"
                } else {
                    "h264_qsv missing - will fall back to libx264"
                }
            );
        }
        Err(_) => println!("  [fail] FFmpeg    not found on PATH"),
    }

    let brain = reelix_bridge::Brain::new(root);
    if brain.available() {
        println!("  [ok]   Python    {}", brain.python().display());
    } else {
        println!(
            "  [fail] Python    venv missing at {}",
            brain.python().display()
        );
    }

    let fonts = root.join(&cfg.paths.fonts_dir);
    if fonts.is_dir() {
        let n = std::fs::read_dir(&fonts)?.filter(|e| e.is_ok()).count();
        println!("  [ok]   Fonts     {n} file(s) in {}", fonts.display());
    } else {
        println!(
            "  [warn] Fonts     {} missing (system fonts will be used)",
            fonts.display()
        );
    }

    let data = PathBuf::from(&cfg.paths.data_dir);
    if data.is_dir() {
        println!("  [ok]   Data      {}", data.display());
    } else {
        println!("  [warn] Data      {} not found", data.display());
    }

    if let Ok(out) = std::process::Command::new("powershell")
        .args([
            "-NoProfile",
            "-Command",
            "(Get-CimInstance Win32_LogicalDisk -Filter \"DeviceID='D:'\").FreeSpace/1GB",
        ])
        .output()
    {
        let free = String::from_utf8_lossy(&out.stdout).trim().to_string();
        if let Ok(gb) = free.parse::<f64>() {
            println!("  [ok]   Disk D:   {gb:.1} GB free");
        }
    }
    Ok(())
}

fn slug(s: &str) -> String {
    let mut out = String::new();
    for c in s.chars() {
        if c.is_ascii_alphanumeric() {
            out.push(c.to_ascii_lowercase());
        } else if !out.ends_with('-') {
            out.push('-');
        }
    }
    let trimmed: String = out.trim_matches('-').chars().take(48).collect();
    if trimmed.is_empty() {
        "short".to_string()
    } else {
        trimmed
    }
}

#[allow(clippy::too_many_arguments)] // CLI orchestration: one flat set of flags
fn make(
    root: &Path,
    input: &str,
    kind: &str,
    style: Option<String>,
    fps: Option<u32>,
    no_gates: bool,
    dry_run: bool,
    out_base: Option<&Path>,
) -> Result<()> {
    let cfg = config(root)?;
    let is_script = input.ends_with(".md") || input.ends_with(".txt");
    let topic = if is_script {
        std::fs::read_to_string(input).with_context(|| format!("reading script {input}"))?
    } else {
        input.to_string()
    };
    let kind: ProjectKind = if kind == "auto" {
        let t = topic.to_lowercase();
        const FINANCE_HINTS: [&str; 12] = [
            "stock", "market", "backtest", "strategy", "sma", "ema", "rsi", "trade", "invest",
            "bond", "index", "sharpe",
        ];
        // whole words only: "smart" is not "sma", "cinema" is not "ema"
        let words: Vec<&str> = t
            .split(|c: char| !c.is_ascii_alphanumeric())
            .filter(|w| !w.is_empty())
            .collect();
        let is_finance = words.iter().any(|w| {
            // "stocks" -> "stock", "strategies" -> "strategy"
            let stem = if let Some(base) = w.strip_suffix("ies") {
                format!("{base}y")
            } else {
                w.trim_end_matches('s').to_string()
            };
            FINANCE_HINTS.contains(&stem.as_str())
        });
        if is_finance {
            ProjectKind::Finance
        } else {
            ProjectKind::Facts
        }
    } else {
        kind.parse()?
    };

    let name = slug(if is_script {
        Path::new(input)
            .file_stem()
            .and_then(|s| s.to_str())
            .unwrap_or("short")
    } else {
        input
    });
    let base = out_base
        .map(|p| p.to_path_buf())
        .unwrap_or_else(|| root.join(&cfg.general.out_dir));
    let project_dir = base.join(&name);
    std::fs::create_dir_all(&project_dir)?;

    let project = Project::new(&name, kind, &topic);
    project.save(&project_dir)?;
    println!("project: {}", project_dir.display());

    let brain = reelix_bridge::Brain::new(root);
    let mut extra: Vec<String> = vec![
        "--kind".into(),
        kind.to_string(),
        "--topic".into(),
        topic.clone(),
        "--style".into(),
        style.unwrap_or_else(|| cfg.render.style.clone()),
    ];
    if let Some(f) = fps {
        extra.push("--fps".into());
        extra.push(f.to_string());
    }
    if no_gates {
        extra.push("--no-gates".into());
    }
    if is_script {
        extra.push("--from-file".into());
    }
    let extra_refs: Vec<&str> = extra.iter().map(String::as_str).collect();

    let pb = ProgressBar::new(3);
    pb.set_style(
        ProgressStyle::with_template("  [{bar:40}] {pos}/{len} {msg}")
            .unwrap()
            .progress_chars("█▓▒░ "),
    );

    pb.set_message("brain: research + script + storyboard");
    let plan = brain.run("plan", &project_dir, &extra_refs)?;
    pb.inc(1);
    println!(
        "  script: {}",
        plan.get("script_path")
            .and_then(|v| v.as_str())
            .unwrap_or("-")
    );
    println!(
        "  scenes: {}",
        plan.get("scene_count")
            .and_then(|v| v.as_u64())
            .unwrap_or(0)
    );

    if dry_run {
        pb.finish_with_message("dry run complete");
        return Ok(());
    }

    if !no_gates {
        if !preview::run(&project_dir, "script", true, 0)? {
            anyhow::bail!("script rejected at the review gate");
        }
        if !preview::run(&project_dir, "storyboard", true, 0)? {
            anyhow::bail!("storyboard rejected at the review gate");
        }
    }

    pb.set_message("brain: voice + captions + audio");
    brain.run("assets", &project_dir, &[])?;
    pb.inc(1);

    pb.set_message("render: 5s preview");
    render_project(root, &project_dir, true, &cfg, fps)?;
    if !no_gates && !preview::run(&project_dir, "preview", true, 0)? {
        anyhow::bail!("preview rejected at the review gate");
    }

    pb.set_message("render: full video");
    render_project(root, &project_dir, false, &cfg, fps)?;
    if !no_gates && !preview::run(&project_dir, "final", true, 0)? {
        anyhow::bail!("final render rejected at the review gate");
    }
    pb.inc(1);

    pb.finish_with_message(format!(
        "done: {}",
        project_dir.join("render.mp4").display()
    ));
    Ok(())
}

fn render(root: &Path, project: &Path, preview: bool) -> Result<()> {
    let cfg = config(root)?;
    render_project(root, project, preview, &cfg, None)
}

fn free_ram_gb() -> Option<f64> {
    let out = std::process::Command::new("powershell")
        .args([
            "-NoProfile",
            "-Command",
            "[math]::Round((Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory/1MB,2)",
        ])
        .output()
        .ok()?;
    let text = String::from_utf8_lossy(&out.stdout)
        .trim()
        .replace(',', ".");
    text.parse().ok()
}

#[allow(clippy::too_many_arguments)]
fn run_llama_server(
    server: &Path,
    model: &str,
    port: &str,
    gpu_layers: &str,
    ctx: &str,
    extra: &[String],
) -> Result<std::process::ExitStatus> {
    std::process::Command::new(server)
        .arg("-m")
        .arg(model)
        .arg("--host")
        .arg("127.0.0.1")
        .arg("--port")
        .arg(port)
        .arg("-ngl")
        .arg(gpu_layers)
        .arg("-c")
        .arg(ctx)
        .arg("--reasoning")
        .arg("off")
        .args(extra)
        .status()
        .with_context(|| format!("running {}", server.display()))
}

fn llm(root: &Path, extra: &[String]) -> Result<()> {
    let cfg = config(root)?;
    let server = root
        .join(&cfg.paths.tools_dir)
        .join("llama.cpp")
        .join("build")
        .join("bin")
        .join("llama-server.exe");
    if !server.is_file() {
        anyhow::bail!(
            "llama-server not found at {}. Build llama.cpp with Vulkan first (see README).",
            server.display()
        );
    }
    if !Path::new(&cfg.llm.model).is_file() {
        anyhow::bail!("model not found: {}", cfg.llm.model);
    }
    let model_gb = std::fs::metadata(&cfg.llm.model)
        .map(|m| m.len() as f64 / 1e9)
        .unwrap_or(0.0);
    if let Some(free) = free_ram_gb() {
        if free < model_gb + 1.0 {
            eprintln!(
                "warning: only {free:.1} GB RAM free and the model is {model_gb:.1} GB \
                 (16 GB is shared with the iGPU). Close other apps if loading fails."
            );
        }
    }
    let port = cfg.llm.server.rsplit(':').next().unwrap_or("8080");
    println!(
        "starting {} on 127.0.0.1:{port} with {}",
        server.display(),
        cfg.llm.model
    );
    let status = run_llama_server(&server, &cfg.llm.model, port, "99", "4096", extra)?;
    if !status.success() {
        eprintln!(
            "[reelix] llama-server failed (usually low shared memory). \
             Retrying on CPU with a 2048 context..."
        );
        let retry = run_llama_server(&server, &cfg.llm.model, port, "0", "2048", extra)?;
        if !retry.success() {
            anyhow::bail!(
                "llama-server exited with {retry}. If it ran out of memory, close other \
                 apps - this machine shares 16 GB with the iGPU."
            );
        }
    }
    Ok(())
}

fn render_project(
    root: &Path,
    project: &Path,
    preview: bool,
    cfg: &Config,
    fps_override: Option<u32>,
) -> Result<()> {
    let storyboard_path = project.join("storyboard.json");
    let sb = reelix_core::Storyboard::load(&storyboard_path)
        .with_context(|| format!("loading {}", storyboard_path.display()))?;

    if sb.width == 0 || sb.height == 0 || sb.width % 2 != 0 || sb.height % 2 != 0 {
        anyhow::bail!(
            "invalid storyboard size {}x{}: width and height must be positive and even",
            sb.width,
            sb.height
        );
    }
    // Layout constants are tuned for the vertical 1080x1920 canvas.
    if sb.width != 1080 || sb.height != 1920 {
        anyhow::bail!(
            "this version lays out for 1080x1920 only (got {}x{})",
            sb.width,
            sb.height
        );
    }
    if sb.duration <= 0.0 {
        anyhow::bail!("storyboard duration must be positive");
    }

    let fps = fps_override.unwrap_or(sb.fps.max(1));
    if fps == 0 {
        anyhow::bail!("fps must be positive");
    }
    let duration = if preview {
        sb.duration.min(5.0)
    } else {
        sb.duration
    };
    let total = (duration * fps as f64).ceil() as u64;

    let audio = sb
        .audio
        .as_ref()
        .map(|a| project.join(a))
        .filter(|p| p.is_file());
    let out = project.join(if preview { "preview.mp4" } else { "render.mp4" });

    let fonts_dir = root.join(&cfg.paths.fonts_dir);
    let mut renderer = reelix_render::Renderer::new(sb.width, sb.height, &fonts_dir)?;
    let mut encoder = reelix_encode::FfmpegEncoder::new(reelix_encode::EncodeOptions {
        out: &out,
        width: sb.width,
        height: sb.height,
        fps,
        codec: &cfg.render.codec,
        bitrate: &cfg.render.bitrate,
        audio: audio.as_deref(),
        duration,
    })?;

    let pb = ProgressBar::new(total);
    pb.set_style(
        ProgressStyle::with_template("  [{bar:45}] {pos}/{len} frames  {percent}%  ETA {eta}")
            .unwrap()
            .progress_chars("█▓▒░ "),
    );

    let mut frame: Vec<u8> = Vec::with_capacity((sb.width * sb.height * 4) as usize);
    for i in 0..total {
        let t = i as f64 / fps as f64;
        renderer.render_frame(&sb, t, &mut frame)?;
        encoder.write_frame(&frame)?;
        pb.inc(1);
    }
    pb.finish_and_clear();
    let path = encoder.finish()?;
    println!("  wrote {}", path.display());
    Ok(())
}

fn queue(root: &Path, file: &Path, out: Option<PathBuf>) -> Result<()> {
    let text = std::fs::read_to_string(file)?;
    let topics: Vec<&str> = text
        .lines()
        .map(str::trim)
        .filter(|l| !l.is_empty())
        .collect();
    println!("queue: {} topic(s)", topics.len());
    let base = out.unwrap_or_else(|| root.join("out"));
    for (i, topic) in topics.iter().enumerate() {
        println!("\n[{}/{}] {topic}", i + 1, topics.len());
        make(root, topic, "auto", None, None, true, false, Some(&base))?;
    }
    println!("outputs are under {}", base.display());
    Ok(())
}
