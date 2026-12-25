use deno_core::{Extension, JsRuntime, PollEventLoopOptions, RuntimeOptions, url::Url, v8};
use deno_web::{BlobStore, BlobStoreTrait};
use std::{
    borrow::Cow,
    panic::{AssertUnwindSafe, catch_unwind},
    rc::Rc,
    sync::{
        Arc,
        atomic::{AtomicBool, Ordering},
    },
};

use crate::{
    cache::ModuleCache,
    control::Control,
    engine::Error,
    host::{EnginePort, Host, pyobservablejs_host},
    loader::{ENGINE_SCHEME, Loader},
    network::Network,
    worker::WorkerPort,
};

const LOCATION: &str = "https://observablehq.com/";

/// What the isolates of one engine share.
#[derive(Clone)]
pub struct Resources {
    pub network: Arc<Network>,
    pub cache: Arc<ModuleCache>,
    pub blobs: Arc<dyn BlobStoreTrait>,
}

impl Resources {
    pub fn new(network: Network, cache: ModuleCache) -> Self {
        Self {
            network: Arc::new(network),
            cache: Arc::new(cache),
            blobs: BlobStore::default_arc(),
        }
    }
}

/// The global scope that an isolate runs, with its connection to the outside.
pub enum Scope {
    Engine(EnginePort),
    Worker(WorkerPort),
}

mod web_sources {
    include!(concat!(env!("OUT_DIR"), "/web_sources.rs"));
}

/// Rebind extension sources to the copies embedded at build time. Upstream
/// descriptors name files in the builder's Cargo registry.
fn embedded(mut extension: Extension) -> Result<Extension, Error> {
    for files in [
        &mut extension.js_files,
        &mut extension.esm_files,
        &mut extension.lazy_loaded_js_files,
        &mut extension.lazy_loaded_esm_files,
    ] {
        let sources = files
            .iter()
            .map(|file| {
                web_sources::SOURCES
                    .iter()
                    .find(|source| source.specifier == file.specifier)
                    .cloned()
                    .ok_or_else(|| {
                        Error::Runtime(format!(
                            "Embedded web source is unavailable: {}",
                            file.specifier
                        ))
                    })
            })
            .collect::<Result<Vec<_>, _>>()?;
        *files = Cow::Owned(sources);
    }
    Ok(extension)
}

fn runtime_error(error: impl std::fmt::Display) -> Error {
    Error::Runtime(error.to_string())
}

/// Own one isolate on the current thread until its module exits or another
/// thread stops it.
pub fn run(control: &Arc<Control>, resources: Resources, scope: Scope) -> Result<(), Error> {
    catch_unwind(AssertUnwindSafe(|| run_isolate(control, resources, scope)))
        .unwrap_or_else(|_| Err(Error::Runtime("The engine thread panicked".into())))
}

fn run_isolate(control: &Arc<Control>, resources: Resources, scope: Scope) -> Result<(), Error> {
    let tokio = tokio::runtime::Builder::new_current_thread()
        .enable_all()
        .build()
        .map_err(runtime_error)?;
    let exhausted = Arc::new(AtomicBool::new(false));
    let result = tokio.block_on(evaluate(control, resources, scope, exhausted.clone()));
    // Blocking network reads finish on their own deadline after the isolate stops.
    tokio.shutdown_background();
    if exhausted.load(Ordering::Acquire) {
        return Err(Error::Memory);
    }
    match result {
        Err(_) if control.closed() => Ok(()),
        Err(Error::Runtime(message)) => {
            let logs = control.recent_logs();
            Err(Error::Runtime(if logs.is_empty() {
                message
            } else {
                format!("{message}\n\nRecent console output:\n{logs}")
            }))
        }
        result => result,
    }
}

async fn evaluate(
    control: &Arc<Control>,
    resources: Resources,
    scope: Scope,
    exhausted: Arc<AtomicBool>,
) -> Result<(), Error> {
    // V8 must finish creating the isolate before its heap callback is installed.
    if control.memory_bytes < 64 * 1024 * 1024 {
        return Err(Error::Memory);
    }
    let entry = match &scope {
        Scope::Engine(_) => "engine.js",
        Scope::Worker(_) => "worker.js",
    };
    let location = Url::parse(LOCATION).map_err(runtime_error)?;
    let mut runtime = JsRuntime::try_new(RuntimeOptions {
        module_loader: Some(Rc::new(Loader(resources.clone()))),
        extensions: vec![
            embedded(deno_webidl::deno_webidl::init())?,
            embedded(deno_web::deno_web::init(
                resources.blobs.clone(),
                Some(location),
                false,
                Default::default(),
            ))?,
            pyobservablejs_host::init(Host::new(control.clone(), resources), scope),
        ],
        create_params: Some(v8::Isolate::create_params().heap_limits(0, control.memory_bytes)),
        ..Default::default()
    })
    .map_err(runtime_error)?;
    let handle = runtime.v8_isolate().thread_safe_handle();
    let heap_handle = handle.clone();
    let heap_control = control.clone();
    runtime.add_near_heap_limit_callback(move |current, _initial| {
        exhausted.store(true, Ordering::Release);
        // Termination ends the running script. The event loop would go on with
        // the next task, so it stops as well.
        heap_handle.terminate_execution();
        heap_control.shutdown.notify_one();
        // V8 aborts the process at the limit. A native call such as `JSON.parse`
        // allocates until it returns, before the termination takes effect.
        current.saturating_add((current / 2).max(64 * 1024 * 1024))
    });
    *control.isolate.lock()? = Some(handle);
    if control.closed() {
        return Err(Error::Closed);
    }
    runtime
        .execute_script("pyobservablejs:bootstrap", include_str!("bootstrap.js"))
        .map_err(runtime_error)?;
    let specifier = Url::parse(&format!("{ENGINE_SCHEME}:/{entry}")).map_err(runtime_error)?;
    let module = runtime
        .load_main_es_module(&specifier)
        .await
        .map_err(runtime_error)?;
    let evaluation = runtime.mod_evaluate(module);
    tokio::select! {
        biased;
        () = control.shutdown.notified() => return Err(Error::Closed),
        result = runtime.run_event_loop(PollEventLoopOptions::default()) => {
            result.map_err(runtime_error)?;
        }
    }
    evaluation.await.map_err(runtime_error)
}
