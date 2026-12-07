//! Review gates: a tiny localhost page with Approve / Reject buttons.
//!
//! No framework, no CDN, no telemetry. The server binds to 127.0.0.1 on a random
//! port, shows the script or storyboard, waits for one decision and exits.

use anyhow::{Context, Result};
use std::io::{BufRead, BufReader, Write};
use std::net::{TcpListener, TcpStream};
use std::path::Path;

pub fn run(project: &Path, gate: &str, open: bool, port: u16) -> Result<bool> {
    let page = render_page(project, gate)?;
    let listener = TcpListener::bind(("127.0.0.1", port)).context("binding preview server")?;
    let addr = listener.local_addr()?;
    let url = format!("http://{addr}/");
    println!("  gate '{gate}' -> {url}  (approve or reject in the browser)");
    if open {
        let _ = std::process::Command::new("cmd")
            .args(["/C", "start", "", &url])
            .spawn();
    }

    let decision = loop {
        let (mut stream, _) = listener.accept()?;
        // Browsers open speculative/idle connections; never block the gate on one.
        let _ = stream.set_read_timeout(Some(std::time::Duration::from_secs(5)));
        let Ok(clone) = stream.try_clone() else {
            continue;
        };
        let mut reader = BufReader::new(clone);
        let mut request_line = String::new();
        if reader.read_line(&mut request_line).unwrap_or(0) == 0 {
            continue;
        }
        loop {
            let mut line = String::new();
            match reader.read_line(&mut line) {
                Ok(0) => break,
                Ok(_) if line == "\r\n" || line == "\n" => break,
                Ok(_) => {}
                Err(_) => break,
            }
        }
        let mut parts = request_line.split_whitespace();
        let method = parts.next().unwrap_or("");
        let path = parts.next().unwrap_or("");
        match (method, path) {
            ("GET", "/") => {
                let _ = respond(&mut stream, 200, "text/html", &page);
            }
            ("POST", "/approve") => {
                let _ = respond(&mut stream, 200, "text/html", &decision_page(true));
                break true;
            }
            ("POST", "/reject") => {
                let _ = respond(&mut stream, 200, "text/html", &decision_page(false));
                break false;
            }
            _ => {
                let _ = respond(&mut stream, 404, "text/plain", "not found");
            }
        }
    };

    let gates = project.join("gates");
    std::fs::create_dir_all(&gates)?;
    let stamp = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_secs())
        .unwrap_or(0);
    std::fs::write(
        gates.join(format!("{gate}.json")),
        serde_json::json!({ "gate": gate, "approved": decision, "at": stamp }).to_string(),
    )?;
    Ok(decision)
}

fn respond(stream: &mut TcpStream, status: u16, content_type: &str, body: &str) -> Result<()> {
    let reason = match status {
        200 => "OK",
        404 => "Not Found",
        _ => "Error",
    };
    write!(
        stream,
        "HTTP/1.1 {status} {reason}\r\nContent-Type: {content_type}\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{body}",
        body.len()
    )?;
    stream.flush()?;
    Ok(())
}

fn esc(s: &str) -> String {
    s.replace('&', "&amp;")
        .replace('<', "&lt;")
        .replace('>', "&gt;")
        .replace('"', "&quot;")
}

fn shell(title: &str, body: &str) -> String {
    format!(
        r#"<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Reelix - {title}</title>
<style>
:root {{ --bg:#070b14; --panel:#0d1424; --ink:#eef4ff; --muted:#8b9ab3; --cyan:#33d9f2; --red:#ff6166; --line:#1b2740; }}
* {{ box-sizing:border-box; }}
body {{ margin:0; background:radial-gradient(1200px 600px at 50% -10%, #10233d 0%, var(--bg) 60%); color:var(--ink);
  font-family:'Segoe UI',system-ui,-apple-system,sans-serif; }}
main {{ max-width:900px; margin:0 auto; padding:48px 28px 80px; }}
.brand {{ display:flex; align-items:center; gap:12px; margin-bottom:28px; color:var(--muted); font-size:14px; letter-spacing:.14em; text-transform:uppercase; }}
.logo {{ width:34px; height:34px; border-radius:10px; background:linear-gradient(135deg,#33d9f2,#6b7cff); box-shadow:0 0 24px #33d9f255; }}
h1 {{ font-size:34px; margin:0 0 8px; }}
h2 {{ font-size:18px; color:var(--muted); font-weight:600; margin:32px 0 10px; text-transform:uppercase; letter-spacing:.08em; }}
.sub {{ color:var(--muted); margin:0 0 28px; }}
.panel {{ background:var(--panel); border:1px solid var(--line); border-radius:16px; padding:20px 22px; margin:12px 0; }}
.beat {{ display:flex; gap:14px; padding:12px 0; border-bottom:1px solid var(--line); }}
.beat:last-child {{ border-bottom:0; }}
.tag {{ flex:0 0 auto; font-family:Consolas,monospace; font-size:12px; color:var(--cyan); border:1px solid #33d9f255; border-radius:999px; padding:2px 10px; height:22px; }}
.mono {{ font-family:Consolas,monospace; }}
.muted {{ color:var(--muted); }}
.hook {{ font-size:26px; font-weight:700; line-height:1.25; }}
table {{ width:100%; border-collapse:collapse; }}
th,td {{ text-align:left; padding:9px 10px; border-bottom:1px solid var(--line); font-size:15px; }}
th {{ color:var(--muted); font-weight:600; font-size:12px; text-transform:uppercase; letter-spacing:.08em; }}
.k {{ color:var(--cyan); font-family:Consolas,monospace; }}
.actions {{ display:flex; gap:14px; margin-top:36px; position:sticky; bottom:20px; }}
button {{ font:inherit; font-weight:700; border:0; border-radius:12px; padding:14px 26px; cursor:pointer; }}
.ok {{ background:var(--cyan); color:#04121a; }}
.no {{ background:#2a1218; color:var(--red); border:1px solid #ff616655; }}
.stat {{ display:inline-block; margin:4px 18px 4px 0; }}
.stat b {{ display:block; font-size:22px; }}
.stat span {{ color:var(--muted); font-size:12px; text-transform:uppercase; letter-spacing:.08em; }}
</style></head><body><main>
<div class="brand"><div class="logo"></div>Reelix - review gate</div>
{body}
<form class="actions" method="post">
  <button class="ok" formaction="/approve">Approve</button>
  <button class="no" formaction="/reject">Reject</button>
</form>
</main></body></html>"#
    )
}

fn decision_page(ok: bool) -> String {
    shell(
        "decision",
        &format!(
            "<h1>{}</h1><p class=\"sub\">You can close this tab and return to the terminal.</p>",
            if ok { "Approved" } else { "Rejected" }
        ),
    )
}

fn read_json(path: &Path) -> Result<serde_json::Value> {
    let raw =
        std::fs::read_to_string(path).with_context(|| format!("reading {}", path.display()))?;
    Ok(serde_json::from_str(&raw)?)
}

fn render_page(project: &Path, gate: &str) -> Result<String> {
    match gate {
        "script" => {
            let s = read_json(&project.join("script.json"))?;
            let mut beats = String::new();
            for (i, b) in s["beats"]
                .as_array()
                .cloned()
                .unwrap_or_default()
                .iter()
                .enumerate()
            {
                let kind = b["visual"]["kind"].as_str().unwrap_or("quote");
                beats.push_str(&format!(
                    "<div class=\"beat\"><span class=\"tag\">{i:02} {}</span><div>{}</div></div>",
                    esc(kind),
                    esc(b["text"].as_str().unwrap_or(""))
                ));
            }
            let body = format!(
                "<h1>{}</h1><p class=\"sub\">Script gate - approve to continue to the storyboard.</p>
                 <div class=\"panel\"><div class=\"mono muted\">{}</div>
                 <div class=\"hook\" style=\"margin:14px 0\">{}</div>{beats}
                 <div class=\"beat\"><span class=\"tag\">payoff</span><div>{}</div></div>
                 <div class=\"beat\"><span class=\"tag\">legal</span><div class=\"muted\">{}</div></div></div>",
                esc(s["title"].as_str().unwrap_or("Reelix Short")),
                esc(s["kicker"].as_str().unwrap_or("")),
                esc(s["hook"].as_str().unwrap_or("")),
                esc(s["payoff"].as_str().unwrap_or("")),
                esc(s["disclaimer"].as_str().unwrap_or("")),
            );
            Ok(shell("Script", &body))
        }
        "storyboard" => {
            let sb = read_json(&project.join("storyboard.json"))?;
            let mut rows = String::new();
            for (i, sc) in sb["scenes"]
                .as_array()
                .cloned()
                .unwrap_or_default()
                .iter()
                .enumerate()
            {
                let start = sc["start"].as_f64().unwrap_or(0.0);
                let end = sc["end"].as_f64().unwrap_or(0.0);
                rows.push_str(&format!(
                    "<tr><td class=\"k\">{i:02}</td><td>{}</td><td class=\"mono\">{start:.2}s - {end:.2}s</td><td class=\"mono\">{:.1}s</td></tr>",
                    esc(sc["kind"].as_str().unwrap_or("?")),
                    end - start
                ));
            }
            let body = format!(
                "<h1>{}</h1><p class=\"sub\">Storyboard gate - approve to synthesize voice and render.</p>
                 <div class=\"panel\"><span class=\"stat\"><b>{}</b><span>seconds</span></span>
                 <span class=\"stat\"><b>{}</b><span>scenes</span></span>
                 <span class=\"stat\"><b>{}x{}</b><span>resolution</span></span>
                 <span class=\"stat\"><b>{} fps</b><span>frame rate</span></span></div>
                 <div class=\"panel\"><table><tr><th>#</th><th>scene</th><th>time</th><th>length</th></tr>{rows}</table></div>
                 <p class=\"muted\">Preview video (if rendered): <span class=\"mono\">{}</span></p>",
                esc(sb["title"].as_str().unwrap_or("Reelix Short")),
                sb["duration"].as_f64().unwrap_or(0.0),
                sb["scenes"].as_array().map(|a| a.len()).unwrap_or(0),
                sb["width"].as_u64().unwrap_or(1080),
                sb["height"].as_u64().unwrap_or(1920),
                sb["fps"].as_u64().unwrap_or(30),
                esc(&project.join("preview.mp4").display().to_string()),
            );
            Ok(shell("Storyboard", &body))
        }
        "preview" => {
            let mut files = String::new();
            for name in ["preview.mp4", "storyboard.json"] {
                let p = project.join(name);
                if p.is_file() {
                    let size = std::fs::metadata(&p).map(|m| m.len()).unwrap_or(0);
                    files.push_str(&format!(
                        "<tr><td class=\"k\">{}</td><td class=\"mono\">{:.2} MB</td></tr>",
                        esc(name),
                        size as f64 / 1_048_576.0
                    ));
                }
            }
            let body = format!(
                "<h1>Preview check</h1><p class=\"sub\">This is the 5 second preview. Approve to render the full video.</p>
                 <div class=\"panel\"><table>{files}</table></div>
                 <p class=\"muted\">Open <span class=\"mono\">{}</span> in your player to watch it.</p>",
                esc(&project.join("preview.mp4").display().to_string())
            );
            Ok(shell("Preview", &body))
        }
        "final" => {
            let mut files = String::new();
            for name in [
                "render.mp4",
                "preview.mp4",
                "cover.png",
                "subtitles.srt",
                "metadata.json",
            ] {
                let p = project.join(name);
                if p.is_file() {
                    let size = std::fs::metadata(&p).map(|m| m.len()).unwrap_or(0);
                    files.push_str(&format!(
                        "<tr><td class=\"k\">{}</td><td class=\"mono\">{:.2} MB</td></tr>",
                        esc(name),
                        size as f64 / 1_048_576.0
                    ));
                }
            }
            let body = format!(
                "<h1>Final check</h1><p class=\"sub\">Approve to keep the render, reject to stop before packaging.</p>
                 <div class=\"panel\"><table>{files}</table></div>
                 <p class=\"muted\">Open <span class=\"mono\">{}</span> in your player to watch it.</p>",
                esc(&project.join("render.mp4").display().to_string())
            );
            Ok(shell("Final", &body))
        }
        other => anyhow::bail!("unknown gate {other:?} (script|storyboard|final)"),
    }
}
