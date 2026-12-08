//! Offscreen frame renderer: storyboard frame -> Vulkan draw calls ->
//! padded readback -> RGBA bytes for the QSV encoder.

use crate::draw::{BarInstance, ShapeVertex, CUBE};
use crate::gpu::Gpu;
use crate::post::PostProcess;
use crate::scene::Painter;
use crate::text::{Fonts, TextEngine, TextVertex};
use anyhow::{Context, Result};
use bytemuck::{Pod, Zeroable};
use reelix_core::Storyboard;
use std::path::Path;

#[repr(C)]
#[derive(Copy, Clone, Pod, Zeroable)]
struct Globals {
    resolution: [f32; 2],
    time: f32,
    _pad: f32,
    view_proj: [[f32; 4]; 4],
    camera: [f32; 3],
    _pad2: f32,
}

const SHAPE_ATTRS: [wgpu::VertexAttribute; 3] =
    wgpu::vertex_attr_array![0 => Float32x4, 1 => Float32x4, 2 => Float32x4];
const TEXT_ATTRS: [wgpu::VertexAttribute; 4] =
    wgpu::vertex_attr_array![0 => Float32x2, 1 => Float32x2, 2 => Float32x4, 3 => Float32x4];
const CUBE_ATTRS: [wgpu::VertexAttribute; 2] =
    wgpu::vertex_attr_array![0 => Float32x3, 1 => Float32x3];
const BAR_ATTRS: [wgpu::VertexAttribute; 9] = wgpu::vertex_attr_array![
    2 => Float32x4, 3 => Float32x4, 4 => Float32x4, 5 => Float32x4,
    6 => Float32x4, 7 => Float32x4, 8 => Float32x4, 9 => Float32x4,
    10 => Float32x4
];

struct Dynamic {
    buffer: wgpu::Buffer,
    capacity: u64,
    usage: wgpu::BufferUsages,
    label: &'static str,
}

impl Dynamic {
    fn new(device: &wgpu::Device, label: &'static str, usage: wgpu::BufferUsages) -> Self {
        let capacity = 64 * 1024;
        let buffer = device.create_buffer(&wgpu::BufferDescriptor {
            label: Some(label),
            size: capacity,
            usage: usage | wgpu::BufferUsages::COPY_DST,
            mapped_at_creation: false,
        });
        Self {
            buffer,
            capacity,
            usage,
            label,
        }
    }

    fn upload<T: Pod>(&mut self, device: &wgpu::Device, queue: &wgpu::Queue, data: &[T]) {
        let bytes: &[u8] = bytemuck::cast_slice(data);
        let needed = bytes.len() as u64;
        if needed == 0 {
            return;
        }
        if needed > self.capacity {
            self.capacity = needed.next_power_of_two().max(64 * 1024);
            self.buffer = device.create_buffer(&wgpu::BufferDescriptor {
                label: Some(self.label),
                size: self.capacity,
                usage: self.usage | wgpu::BufferUsages::COPY_DST,
                mapped_at_creation: false,
            });
        }
        queue.write_buffer(&self.buffer, 0, bytes);
    }
}

pub struct Renderer {
    gpu: Gpu,
    width: u32,
    height: u32,
    bg_pipeline: wgpu::RenderPipeline,
    shape_pipeline: wgpu::RenderPipeline,
    text_pipeline: wgpu::RenderPipeline,
    bar_pipeline: wgpu::RenderPipeline,
    globals: wgpu::Buffer,
    bind_group: wgpu::BindGroup,
    text_engine: TextEngine,
    // Kept alive alongside its views: the scene pass renders into `color_view`
    // and the post pass samples it.
    _target: wgpu::Texture,
    color_view: wgpu::TextureView,
    post: PostProcess,
    depth_view: wgpu::TextureView,
    readback: wgpu::Buffer,
    padded_row: u32,
    shapes: Dynamic,
    texts: Dynamic,
    bars: Dynamic,
    cube: wgpu::Buffer,
    frame_index: u64,
}

impl Renderer {
    pub fn new(width: u32, height: u32, fonts_dir: &Path) -> Result<Self> {
        let gpu = Gpu::new()?;
        let device = &gpu.device;

        let fonts = load_fonts(fonts_dir)?;
        let text_engine = TextEngine::new(device, fonts);

        let globals = device.create_buffer(&wgpu::BufferDescriptor {
            label: Some("globals"),
            size: std::mem::size_of::<Globals>() as u64,
            usage: wgpu::BufferUsages::UNIFORM | wgpu::BufferUsages::COPY_DST,
            mapped_at_creation: false,
        });

        let bgl = device.create_bind_group_layout(&wgpu::BindGroupLayoutDescriptor {
            label: Some("globals bgl"),
            entries: &[
                wgpu::BindGroupLayoutEntry {
                    binding: 0,
                    visibility: wgpu::ShaderStages::VERTEX_FRAGMENT,
                    ty: wgpu::BindingType::Buffer {
                        ty: wgpu::BufferBindingType::Uniform,
                        has_dynamic_offset: false,
                        min_binding_size: None,
                    },
                    count: None,
                },
                wgpu::BindGroupLayoutEntry {
                    binding: 1,
                    visibility: wgpu::ShaderStages::FRAGMENT,
                    ty: wgpu::BindingType::Texture {
                        sample_type: wgpu::TextureSampleType::Float { filterable: true },
                        view_dimension: wgpu::TextureViewDimension::D2,
                        multisampled: false,
                    },
                    count: None,
                },
                wgpu::BindGroupLayoutEntry {
                    binding: 2,
                    visibility: wgpu::ShaderStages::FRAGMENT,
                    ty: wgpu::BindingType::Sampler(wgpu::SamplerBindingType::Filtering),
                    count: None,
                },
            ],
        });

        let bind_group = device.create_bind_group(&wgpu::BindGroupDescriptor {
            label: Some("globals bg"),
            layout: &bgl,
            entries: &[
                wgpu::BindGroupEntry {
                    binding: 0,
                    resource: globals.as_entire_binding(),
                },
                wgpu::BindGroupEntry {
                    binding: 1,
                    resource: wgpu::BindingResource::TextureView(&text_engine.view),
                },
                wgpu::BindGroupEntry {
                    binding: 2,
                    resource: wgpu::BindingResource::Sampler(&text_engine.sampler),
                },
            ],
        });

        let layout = device.create_pipeline_layout(&wgpu::PipelineLayoutDescriptor {
            label: Some("reelix layout"),
            bind_group_layouts: &[&bgl],
            push_constant_ranges: &[],
        });

        let bg_shader = shader(device, "bg", include_str!("shaders/bg.wgsl"));
        let shape_shader = shader(device, "shape", include_str!("shaders/shape.wgsl"));
        let text_shader = shader(device, "text", include_str!("shaders/text.wgsl"));
        let bar_shader = shader(device, "bar", include_str!("shaders/bar.wgsl"));

        let target_format = wgpu::TextureFormat::Rgba8Unorm;

        let bg_pipeline = device.create_render_pipeline(&wgpu::RenderPipelineDescriptor {
            label: Some("bg"),
            layout: Some(&layout),
            vertex: wgpu::VertexState {
                module: &bg_shader,
                entry_point: "vs",
                compilation_options: Default::default(),
                buffers: &[],
            },
            fragment: Some(wgpu::FragmentState {
                module: &bg_shader,
                entry_point: "fs",
                compilation_options: Default::default(),
                targets: &[Some(wgpu::ColorTargetState {
                    format: target_format,
                    blend: Some(wgpu::BlendState::REPLACE),
                    write_mask: wgpu::ColorWrites::ALL,
                })],
            }),
            primitive: wgpu::PrimitiveState::default(),
            depth_stencil: Some(no_depth_state()),
            multisample: wgpu::MultisampleState::default(),
            multiview: None,
        });

        let shape_pipeline = device.create_render_pipeline(&wgpu::RenderPipelineDescriptor {
            label: Some("shape"),
            layout: Some(&layout),
            vertex: wgpu::VertexState {
                module: &shape_shader,
                entry_point: "vs",
                compilation_options: Default::default(),
                buffers: &[wgpu::VertexBufferLayout {
                    array_stride: std::mem::size_of::<ShapeVertex>() as u64,
                    step_mode: wgpu::VertexStepMode::Instance,
                    attributes: &SHAPE_ATTRS,
                }],
            },
            fragment: Some(wgpu::FragmentState {
                module: &shape_shader,
                entry_point: "fs",
                compilation_options: Default::default(),
                targets: &[Some(wgpu::ColorTargetState {
                    format: target_format,
                    blend: Some(wgpu::BlendState::ALPHA_BLENDING),
                    write_mask: wgpu::ColorWrites::ALL,
                })],
            }),
            primitive: wgpu::PrimitiveState::default(),
            depth_stencil: Some(no_depth_state()),
            multisample: wgpu::MultisampleState::default(),
            multiview: None,
        });

        let text_pipeline = device.create_render_pipeline(&wgpu::RenderPipelineDescriptor {
            label: Some("text"),
            layout: Some(&layout),
            vertex: wgpu::VertexState {
                module: &text_shader,
                entry_point: "vs",
                compilation_options: Default::default(),
                buffers: &[wgpu::VertexBufferLayout {
                    array_stride: std::mem::size_of::<TextVertex>() as u64,
                    step_mode: wgpu::VertexStepMode::Instance,
                    attributes: &TEXT_ATTRS,
                }],
            },
            fragment: Some(wgpu::FragmentState {
                module: &text_shader,
                entry_point: "fs",
                compilation_options: Default::default(),
                targets: &[Some(wgpu::ColorTargetState {
                    format: target_format,
                    blend: Some(wgpu::BlendState::ALPHA_BLENDING),
                    write_mask: wgpu::ColorWrites::ALL,
                })],
            }),
            primitive: wgpu::PrimitiveState::default(),
            depth_stencil: Some(no_depth_state()),
            multisample: wgpu::MultisampleState::default(),
            multiview: None,
        });

        let bar_pipeline = device.create_render_pipeline(&wgpu::RenderPipelineDescriptor {
            label: Some("bar"),
            layout: Some(&layout),
            vertex: wgpu::VertexState {
                module: &bar_shader,
                entry_point: "vs",
                compilation_options: Default::default(),
                buffers: &[
                    wgpu::VertexBufferLayout {
                        array_stride: (std::mem::size_of::<f32>() * 6) as u64,
                        step_mode: wgpu::VertexStepMode::Vertex,
                        attributes: &CUBE_ATTRS,
                    },
                    wgpu::VertexBufferLayout {
                        array_stride: std::mem::size_of::<BarInstance>() as u64,
                        step_mode: wgpu::VertexStepMode::Instance,
                        attributes: &BAR_ATTRS,
                    },
                ],
            },
            fragment: Some(wgpu::FragmentState {
                module: &bar_shader,
                entry_point: "fs",
                compilation_options: Default::default(),
                targets: &[Some(wgpu::ColorTargetState {
                    format: target_format,
                    blend: Some(wgpu::BlendState::ALPHA_BLENDING),
                    write_mask: wgpu::ColorWrites::ALL,
                })],
            }),
            primitive: wgpu::PrimitiveState {
                cull_mode: None,
                ..Default::default()
            },
            depth_stencil: Some(wgpu::DepthStencilState {
                format: wgpu::TextureFormat::Depth32Float,
                depth_write_enabled: true,
                depth_compare: wgpu::CompareFunction::Less,
                stencil: wgpu::StencilState::default(),
                bias: wgpu::DepthBiasState::default(),
            }),
            multisample: wgpu::MultisampleState::default(),
            multiview: None,
        });

        let target = device.create_texture(&wgpu::TextureDescriptor {
            label: Some("frame target"),
            size: wgpu::Extent3d {
                width,
                height,
                depth_or_array_layers: 1,
            },
            mip_level_count: 1,
            sample_count: 1,
            dimension: wgpu::TextureDimension::D2,
            format: target_format,
            usage: wgpu::TextureUsages::RENDER_ATTACHMENT
                | wgpu::TextureUsages::COPY_SRC
                | wgpu::TextureUsages::TEXTURE_BINDING,
            view_formats: &[],
        });

        let depth = device.create_texture(&wgpu::TextureDescriptor {
            label: Some("depth"),
            size: wgpu::Extent3d {
                width,
                height,
                depth_or_array_layers: 1,
            },
            mip_level_count: 1,
            sample_count: 1,
            dimension: wgpu::TextureDimension::D2,
            format: wgpu::TextureFormat::Depth32Float,
            usage: wgpu::TextureUsages::RENDER_ATTACHMENT,
            view_formats: &[],
        });

        let color_view = target.create_view(&wgpu::TextureViewDescriptor::default());
        let depth_view = depth.create_view(&wgpu::TextureViewDescriptor::default());

        // The post pass samples the scene target and writes `final_target`,
        // which is what gets read back for the encoder.
        let post = PostProcess::new(device, width, height, target_format, &globals, &color_view);

        let unpadded = width * 4;
        let align = wgpu::COPY_BYTES_PER_ROW_ALIGNMENT;
        let padded_row = unpadded.div_ceil(align) * align;
        let readback = device.create_buffer(&wgpu::BufferDescriptor {
            label: Some("readback"),
            size: (padded_row * height) as u64,
            usage: wgpu::BufferUsages::COPY_DST | wgpu::BufferUsages::MAP_READ,
            mapped_at_creation: false,
        });

        let cube = device.create_buffer(&wgpu::BufferDescriptor {
            label: Some("cube"),
            size: std::mem::size_of_val(&CUBE) as u64,
            usage: wgpu::BufferUsages::VERTEX | wgpu::BufferUsages::COPY_DST,
            mapped_at_creation: false,
        });
        gpu.queue
            .write_buffer(&cube, 0, bytemuck::cast_slice(&CUBE));

        Ok(Self {
            width,
            height,
            bg_pipeline,
            shape_pipeline,
            text_pipeline,
            bar_pipeline,
            globals,
            bind_group,
            text_engine,
            _target: target,
            color_view,
            post,
            depth_view,
            readback,
            padded_row,
            shapes: Dynamic::new(device, "shape instances", wgpu::BufferUsages::VERTEX),
            texts: Dynamic::new(device, "text instances", wgpu::BufferUsages::VERTEX),
            bars: Dynamic::new(device, "bar instances", wgpu::BufferUsages::VERTEX),
            cube,
            frame_index: 0,
            gpu,
        })
    }

    /// Render one frame into `out` as tightly packed RGBA (reused across frames).
    pub fn render_frame(&mut self, sb: &Storyboard, time: f64, out: &mut Vec<u8>) -> Result<()> {
        let frame = Painter::paint(&mut self.text_engine, &self.gpu.queue, sb, time);

        let globals = Globals {
            resolution: [self.width as f32, self.height as f32],
            time: time as f32,
            _pad: 0.0,
            view_proj: frame.view_proj.to_cols_array_2d(),
            camera: frame.camera_eye.to_array(),
            _pad2: 0.0,
        };
        self.gpu
            .queue
            .write_buffer(&self.globals, 0, bytemuck::bytes_of(&globals));

        self.shapes
            .upload(&self.gpu.device, &self.gpu.queue, &frame.draw.shapes);
        self.texts
            .upload(&self.gpu.device, &self.gpu.queue, &frame.draw.text);
        self.bars
            .upload(&self.gpu.device, &self.gpu.queue, &frame.draw.bars);

        if std::env::var_os("REELIX_DEBUG").is_some() {
            eprintln!(
                "[reelix] shapes={} text={} bars={}",
                frame.draw.shapes.len(),
                frame.draw.text.len(),
                frame.draw.bars.len()
            );
            if let Some(v) = frame.draw.text.first() {
                eprintln!(
                    "[reelix] text0 pos={:?} uv={:?} color={:?}",
                    v.pos, v.uv, v.color
                );
            }
            if self.frame_index == 0 {
                let nz = self
                    .text_engine
                    .debug_atlas_nonzero(&self.gpu.device, &self.gpu.queue);
                eprintln!("[reelix] atlas nonzero bytes = {nz}");
            }
        }

        let mut encoder = self
            .gpu
            .device
            .create_command_encoder(&wgpu::CommandEncoderDescriptor {
                label: Some("frame"),
            });
        {
            let mut pass = encoder.begin_render_pass(&wgpu::RenderPassDescriptor {
                label: Some("scene"),
                color_attachments: &[Some(wgpu::RenderPassColorAttachment {
                    view: &self.color_view,
                    resolve_target: None,
                    ops: wgpu::Operations {
                        load: wgpu::LoadOp::Clear(wgpu::Color::BLACK),
                        store: wgpu::StoreOp::Store,
                    },
                })],
                depth_stencil_attachment: Some(wgpu::RenderPassDepthStencilAttachment {
                    view: &self.depth_view,
                    depth_ops: Some(wgpu::Operations {
                        load: wgpu::LoadOp::Clear(1.0),
                        store: wgpu::StoreOp::Discard,
                    }),
                    stencil_ops: None,
                }),
                timestamp_writes: None,
                occlusion_query_set: None,
            });
            pass.set_bind_group(0, &self.bind_group, &[]);

            pass.set_pipeline(&self.bg_pipeline);
            pass.draw(0..6, 0..1);

            if !frame.draw.bars.is_empty() {
                pass.set_pipeline(&self.bar_pipeline);
                pass.set_vertex_buffer(0, self.cube.slice(..));
                pass.set_vertex_buffer(1, self.bars.buffer.slice(..));
                pass.draw(0..36, 0..frame.draw.bars.len() as u32);
            }

            if !frame.draw.shapes.is_empty() {
                pass.set_pipeline(&self.shape_pipeline);
                pass.set_vertex_buffer(0, self.shapes.buffer.slice(..));
                pass.draw(0..6, 0..frame.draw.shapes.len() as u32);
            }

            if !frame.draw.text.is_empty() {
                pass.set_pipeline(&self.text_pipeline);
                pass.set_vertex_buffer(0, self.texts.buffer.slice(..));
                pass.draw(0..6, 0..frame.draw.text.len() as u32);
            }
        }

        self.post.render(&mut encoder);

        encoder.copy_texture_to_buffer(
            wgpu::ImageCopyTexture {
                texture: self.post.final_target(),
                mip_level: 0,
                origin: wgpu::Origin3d::ZERO,
                aspect: wgpu::TextureAspect::All,
            },
            wgpu::ImageCopyBuffer {
                buffer: &self.readback,
                layout: wgpu::ImageDataLayout {
                    offset: 0,
                    bytes_per_row: Some(self.padded_row),
                    rows_per_image: Some(self.height),
                },
            },
            wgpu::Extent3d {
                width: self.width,
                height: self.height,
                depth_or_array_layers: 1,
            },
        );
        self.gpu.queue.submit([encoder.finish()]);

        let slice = self.readback.slice(..);
        let (tx, rx) = std::sync::mpsc::channel();
        slice.map_async(wgpu::MapMode::Read, move |res| {
            let _ = tx.send(res);
        });
        self.gpu.device.poll(wgpu::Maintain::Wait);
        rx.recv()
            .context("readback channel closed")?
            .context("readback map failed")?;

        let mapped = slice.get_mapped_range();
        out.clear();
        out.reserve((self.width * self.height * 4) as usize);
        let row_bytes = (self.width * 4) as usize;
        for y in 0..self.height as usize {
            let start = y * self.padded_row as usize;
            out.extend_from_slice(&mapped[start..start + row_bytes]);
        }
        drop(mapped);
        self.readback.unmap();

        self.frame_index += 1;
        Ok(())
    }
}

fn no_depth_state() -> wgpu::DepthStencilState {
    wgpu::DepthStencilState {
        format: wgpu::TextureFormat::Depth32Float,
        depth_write_enabled: false,
        depth_compare: wgpu::CompareFunction::Always,
        stencil: wgpu::StencilState::default(),
        bias: wgpu::DepthBiasState::default(),
    }
}

fn shader(device: &wgpu::Device, label: &str, src: &str) -> wgpu::ShaderModule {
    device.create_shader_module(wgpu::ShaderModuleDescriptor {
        label: Some(label),
        source: wgpu::ShaderSource::Wgsl(src.into()),
    })
}

fn load_fonts(fonts_dir: &Path) -> Result<Fonts> {
    let win = Path::new("C:/Windows/Fonts");
    let pick = |name: &str, fallback: &str| -> std::path::PathBuf {
        let local = fonts_dir.join(name);
        if local.is_file() {
            return local;
        }
        let sys = win.join(fallback);
        if sys.is_file() {
            eprintln!(
                "[reelix] warning: {} is missing - falling back to system font {}",
                local.display(),
                sys.display()
            );
            return sys;
        }
        eprintln!(
            "[reelix] warning: {} and {} are missing - falling back to Arial",
            local.display(),
            sys.display()
        );
        win.join("arial.ttf")
    };
    Fonts::load(
        &pick("display.ttf", "seguibl.ttf"),
        &pick("bold.ttf", "segoeuib.ttf"),
        &pick("regular.ttf", "segoeui.ttf"),
        &pick("mono.ttf", "consola.ttf"),
    )
}
