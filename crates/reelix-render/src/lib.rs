//! Reelix GPU renderer: wgpu/Vulkan on the Intel Iris Xe iGPU.
//!
//! The renderer owns everything visual. It renders a storyboard one frame at a
//! time into an offscreen RGBA target, reads the frames back and hands them to
//! the FFmpeg/QSV encoder. Nothing here talks to the network.

pub mod anim;
pub mod draw;
pub mod gpu;
pub mod palette;
pub mod post;
pub mod renderer;
pub mod scene;
pub mod text;
pub mod theme;

pub use gpu::Gpu;
pub use renderer::Renderer;

/// Quick adapter probe used by `reelix doctor`.
pub fn probe_gpu() -> anyhow::Result<String> {
    let gpu = Gpu::new()?;
    let info = &gpu.adapter_info;
    Ok(format!(
        "{} | {:?} | {:?} backend | driver {}",
        info.name, info.device_type, info.backend, info.driver
    ))
}
