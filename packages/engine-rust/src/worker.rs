//! Web workers: isolates on their own threads that an isolate starts and owns.

use deno_core::{OpState, ToV8, convert::Uint8Array, op2};
use deno_error::JsErrorBox;
use std::{cell::RefCell, collections::HashMap, rc::Rc, sync::Arc, thread};
use tokio::sync::{
    Mutex,
    mpsc::{UnboundedReceiver, UnboundedSender, unbounded_channel},
};

use crate::{
    control::Control,
    engine::{CLOSE_LIMIT, Error, spawn_isolate_thread},
    host::Host,
    isolate::{self, Scope},
};

/// What a worker reports to the isolate that started it.
enum WorkerEvent {
    /// A value in V8's serialization format.
    Message(Vec<u8>),
    Error(String),
}

#[derive(Clone, ToV8)]
pub struct WorkerScript {
    url: String,
    module: bool,
    name: String,
}

/// A worker scope's connection to its owner.
pub struct WorkerPort {
    script: WorkerScript,
    inbound: Arc<Mutex<UnboundedReceiver<Vec<u8>>>>,
    outbound: UnboundedSender<WorkerEvent>,
}

/// An owner's connection to its worker. Dropping it stops the worker.
struct WorkerHandle {
    control: Arc<Control>,
    inbound: UnboundedSender<Vec<u8>>,
    outbound: Arc<Mutex<UnboundedReceiver<WorkerEvent>>>,
}

impl Drop for WorkerHandle {
    fn drop(&mut self) {
        // The worker thread owns everything that it uses, so its owner continues
        // while a blocking request in the worker runs out.
        let control = self.control.clone();
        let stop = move || {
            let _ = control.stop_and_wait(CLOSE_LIMIT);
        };
        let _ = self.control.stop();
        let _ = thread::Builder::new()
            .name("observablejs-worker-stop".into())
            .spawn(stop);
    }
}

#[derive(Default)]
pub struct Workers {
    handles: HashMap<u32, WorkerHandle>,
    last: u32,
}

#[op2(fast)]
pub fn op_worker_start(
    state: &mut OpState,
    #[string] url: String,
    module: bool,
    #[string] name: String,
) -> Result<u32, JsErrorBox> {
    let host = state.borrow_mut::<Host>();
    let control = Control::new(host.control.memory_bytes);
    let (inbound, scope_inbound) = unbounded_channel();
    let (scope_outbound, outbound) = unbounded_channel();
    let script = WorkerScript { url, module, name };
    let (resources, thread_control) = (host.resources.clone(), control.clone());
    spawn_isolate_thread(Box::new(move || {
        let failures = scope_outbound.clone();
        let scope = Scope::Worker(WorkerPort {
            script,
            inbound: Arc::new(Mutex::new(scope_inbound)),
            outbound: scope_outbound,
        });
        match isolate::run(&thread_control, resources, scope) {
            Ok(()) | Err(Error::Closed) => {}
            Err(error) => {
                let _ = failures.send(WorkerEvent::Error(error.to_string()));
            }
        }
        thread_control.finish();
    }))
    .map_err(|error| JsErrorBox::generic(error.to_string()))?;
    host.workers.last += 1;
    let id = host.workers.last;
    host.workers.handles.insert(
        id,
        WorkerHandle {
            control,
            inbound,
            outbound: Arc::new(Mutex::new(outbound)),
        },
    );
    Ok(id)
}

#[op2(fast)]
pub fn op_worker_post(state: &mut OpState, id: u32, #[buffer] value: &[u8]) {
    if let Some(worker) = state.borrow::<Host>().workers.handles.get(&id) {
        // A worker that closed itself accepts no messages, as in browsers.
        let _ = worker.inbound.send(value.to_vec());
    }
}

#[derive(ToV8)]
pub struct WorkerReport {
    value: Option<Uint8Array>,
    error: Option<String>,
}

/// Wait for the next report. Returns null after the worker stopped.
#[op2]
pub async fn op_worker_receive(state: Rc<RefCell<OpState>>, id: u32) -> Option<WorkerReport> {
    let outbound = {
        let state = state.borrow();
        let worker = state.borrow::<Host>().workers.handles.get(&id)?;
        worker.outbound.clone()
    };
    let mut outbound = outbound.lock().await;
    Some(match outbound.recv().await? {
        WorkerEvent::Message(value) => WorkerReport {
            value: Some(value.into()),
            error: None,
        },
        WorkerEvent::Error(error) => WorkerReport {
            value: None,
            error: Some(error),
        },
    })
}

#[op2(fast)]
pub fn op_worker_stop(state: &mut OpState, id: u32) {
    state.borrow_mut::<Host>().workers.handles.remove(&id);
}

#[op2]
pub fn op_worker_script(state: &mut OpState) -> WorkerScript {
    state.borrow::<WorkerPort>().script.clone()
}

#[op2(fast)]
pub fn op_worker_scope_post(state: &mut OpState, #[buffer] value: &[u8]) {
    let port = state.borrow::<WorkerPort>();
    // The owner is gone only while this isolate stops.
    let _ = port.outbound.send(WorkerEvent::Message(value.to_vec()));
}

#[op2(fast)]
pub fn op_worker_scope_fail(state: &mut OpState, #[string] message: &str) {
    let port = state.borrow::<WorkerPort>();
    let _ = port.outbound.send(WorkerEvent::Error(message.to_owned()));
}

/// Leave the event loop after the running task, as `close()` in a worker does.
#[op2(fast)]
pub fn op_worker_scope_close(state: &mut OpState) {
    state.borrow::<Host>().control.shutdown.notify_one();
}

/// Wait for the next message of the owner. Returns null after the owner is gone.
#[op2]
pub async fn op_worker_scope_receive(state: Rc<RefCell<OpState>>) -> Option<Uint8Array> {
    let inbound = state.borrow().borrow::<WorkerPort>().inbound.clone();
    let mut inbound = inbound.lock().await;
    inbound.recv().await.map(Uint8Array::from)
}
