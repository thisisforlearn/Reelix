use anyhow::{Context, Result};

/// A wgpu device created on the Vulkan backend of the integrated GPU.
pub struct Gpu {
    pub device: wgpu::Device,
    pub queue: wgpu::Queue,
    pub adapter_info: wgpu::AdapterInfo,
}

impl Gpu {
    pub fn new() -> Result<Self> {
        let instance = wgpu::Instance::new(wgpu::InstanceDescriptor {
            backends: wgpu::Backends::VULKAN,
            ..Default::default()
        });

        // iGPU-first: ask for the low-power adapter, which is the Iris Xe here.
        let adapter = pollster::block_on(instance.request_adapter(&wgpu::RequestAdapterOptions {
            power_preference: wgpu::PowerPreference::LowPower,
            force_fallback_adapter: false,
            compatible_surface: None,
        }))
        .context("no Vulkan adapter found (is the Intel driver installed?)")?;

        let adapter_info = adapter.get_info();
        if !adapter_info.name.to_lowercase().contains("intel") {
            eprintln!(
                "[reelix] warning: adapter is {:?}, expected the Intel iGPU",
                adapter_info.name
            );
        }

        let (device, queue) = pollster::block_on(adapter.request_device(
            &wgpu::DeviceDescriptor {
                label: Some("reelix"),
                required_features: wgpu::Features::empty(),
                required_limits: wgpu::Limits::downlevel_defaults().using_resolution(
                    wgpu::Limits::downlevel_defaults(),
                ),
            },
            None,
        ))
        .context("failed to create wgpu device")?;

        Ok(Self { device, queue, adapter_info })
    }
}
