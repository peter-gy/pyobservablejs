use deno_core::{JsBuffer, OpState, ToV8, convert::Uint8Array, op2, url::Url};
use deno_error::JsErrorBox;
use serde::Deserialize;
use std::{cell::RefCell, rc::Rc, sync::Arc, sync::mpsc::Sender};
use tokio::sync::{Mutex, mpsc::UnboundedReceiver};

use crate::{
    control::Control,
    engine::{MAX_MESSAGE, Message},
    isolate::{Resources, Scope},
    network,
    worker::{
        Workers, op_worker_post, op_worker_receive, op_worker_scope_close, op_worker_scope_fail,
        op_worker_scope_post, op_worker_scope_receive, op_worker_script, op_worker_start,
        op_worker_stop,
    },
};

/// Per-isolate state behind the host operations.
pub struct Host {
    pub control: Arc<Control>,
    pub resources: Resources,
    pub workers: Workers,
}

impl Host {
    pub fn new(control: Arc<Control>, resources: Resources) -> Self {
        Self {
            control,
            resources,
            workers: Workers::default(),
        }
    }
}

/// The engine isolate's channels to its handle.
pub struct EnginePort {
    outbound: Sender<Message>,
    inbound: Arc<Mutex<UnboundedReceiver<String>>>,
}

impl EnginePort {
    pub fn new(inbound: UnboundedReceiver<String>, outbound: Sender<Message>) -> Self {
        Self {
            outbound,
            inbound: Arc::new(Mutex::new(inbound)),
        }
    }
}

#[op2]
fn op_engine_send(
    state: &mut OpState,
    #[string] header: String,
    #[serde] buffers: Vec<JsBuffer>,
) -> Result<(), JsErrorBox> {
    let size = buffers.iter().fold(header.len(), |total, buffer| {
        total.saturating_add(buffer.len())
    });
    if size > MAX_MESSAGE {
        return Err(JsErrorBox::range_error(
            "Notebook response exceeds the transport limit",
        ));
    }
    // A send fails only after Python closed the engine; the isolate stops next.
    let _ = state.borrow::<EnginePort>().outbound.send(Message {
        header: header.into_bytes(),
        buffers: buffers.iter().map(|buffer| buffer.to_vec()).collect(),
    });
    Ok(())
}

#[op2]
#[string]
async fn op_engine_receive(state: Rc<RefCell<OpState>>) -> Option<String> {
    let inbound = state.borrow().borrow::<EnginePort>().inbound.clone();
    let mut inbound = inbound.lock().await;
    inbound.recv().await
}

#[derive(Deserialize)]
struct FetchRequest {
    method: String,
    url: String,
    headers: Vec<(String, String)>,
    body: Option<JsBuffer>,
}

#[derive(ToV8)]
struct FetchResponse {
    status: u16,
    status_text: String,
    url: String,
    /// Alternating header names and values.
    headers: Vec<String>,
    body: Uint8Array,
}

impl From<network::Response> for FetchResponse {
    fn from(response: network::Response) -> Self {
        Self {
            status: response.status,
            status_text: response.status_text,
            url: response.url.into(),
            headers: response
                .headers
                .into_iter()
                .flat_map(|(name, value)| [name, value])
                .collect(),
            body: response.body.into(),
        }
    }
}

/// Validate a request. Blocks on the network when called.
fn prepare(
    resources: &Resources,
    request: FetchRequest,
) -> Result<impl FnOnce() -> Result<network::Response, JsErrorBox> + Send + 'static, JsErrorBox> {
    let url = Url::parse(&request.url)
        .map_err(|_| JsErrorBox::type_error(format!("Invalid URL: {}", request.url)))?;
    let network = resources.network.clone();
    let (method, headers) = (request.method, request.headers);
    let body = request.body.map(|body| body.to_vec());
    Ok(move || match url.scheme() {
        "data" => {
            let (media_type, body) = network::data_url(&url)?;
            Ok(network::Response {
                status: 200,
                status_text: "OK".into(),
                url,
                headers: vec![("content-type".into(), media_type)],
                body,
            })
        }
        "http" | "https" => network::send(
            &network,
            network::Request {
                method,
                url,
                headers,
                body,
            },
        ),
        scheme => Err(JsErrorBox::type_error(format!(
            "Unsupported fetch URL scheme \"{scheme}:\""
        ))),
    })
}

#[op2]
async fn op_engine_fetch(
    state: Rc<RefCell<OpState>>,
    #[serde] request: FetchRequest,
) -> Result<FetchResponse, JsErrorBox> {
    let send = prepare(&state.borrow().borrow::<Host>().resources, request)?;
    Ok(tokio::task::spawn_blocking(send)
        .await
        .map_err(|error| JsErrorBox::generic(error.to_string()))??
        .into())
}

/// Fetch on the calling thread, for the synchronous loading that workers may do.
#[op2]
fn op_engine_fetch_sync(
    state: &mut OpState,
    #[serde] request: FetchRequest,
) -> Result<FetchResponse, JsErrorBox> {
    Ok(prepare(&state.borrow::<Host>().resources, request)?()?.into())
}

#[derive(ToV8)]
struct BlobContent {
    media_type: String,
    body: Uint8Array,
}

/// Read a `blob:` URL that any isolate of this engine created.
#[op2]
fn op_engine_blob(state: &mut OpState, #[string] url: &str) -> Option<BlobContent> {
    let blobs = &state.borrow::<Host>().resources.blobs;
    let blob = blobs.get_object_url(Url::parse(url).ok()?)?;
    // Every part is in memory, so the read is ready at once.
    let body = deno_core::futures::executor::block_on(blob.read_all());
    Some(BlobContent {
        media_type: blob.media_type.clone(),
        body: body.into(),
    })
}

#[op2(fast)]
fn op_engine_random(#[buffer] bytes: &mut [u8]) -> Result<(), JsErrorBox> {
    getrandom::fill(bytes).map_err(|error| JsErrorBox::generic(error.to_string()))
}

#[op2(fast)]
fn op_engine_log(state: &mut OpState, #[string] message: &str) {
    state.borrow::<Host>().control.log(message);
}

deno_core::extension!(
    pyobservablejs_host,
    ops = [
        op_engine_send,
        op_engine_receive,
        op_engine_fetch,
        op_engine_fetch_sync,
        op_engine_blob,
        op_engine_random,
        op_engine_log,
        op_worker_start,
        op_worker_post,
        op_worker_receive,
        op_worker_stop,
        op_worker_script,
        op_worker_scope_post,
        op_worker_scope_receive,
        op_worker_scope_fail,
        op_worker_scope_close,
    ],
    options = { host: Host, scope: Scope },
    state = |state, options| {
        state.put(options.host);
        match options.scope {
            Scope::Engine(port) => state.put(port),
            Scope::Worker(port) => state.put(port),
        }
    },
);
