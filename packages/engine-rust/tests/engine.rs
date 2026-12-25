#![allow(
    clippy::unwrap_used,
    clippy::expect_used,
    reason = "test helpers fail the test on an unexpected engine reply"
)]

use pyobservablejs_engine_rust::{Engine, EngineOptions, Error, Network};
use serde_json::{Value, json};
use std::time::{Duration, Instant};

const WAIT: Duration = Duration::from_secs(30);

fn offline() -> Engine {
    let engine = Engine::start(EngineOptions::new(Network::Hosts(vec![]))).unwrap();
    assert_eq!(header(&engine), json!({"type": "ready", "protocol": 1}));
    engine
}

fn header(engine: &Engine) -> Value {
    let message = engine.receive(Some(WAIT)).unwrap().expect("engine reply");
    serde_json::from_slice(&message.header).unwrap()
}

fn request(engine: &Engine, id: &str, operation: &str, fields: Value) -> Value {
    let mut message = json!({"type": "request", "id": id, "operation": operation});
    message
        .as_object_mut()
        .unwrap()
        .extend(fields.as_object().unwrap().clone());
    engine.send(message.to_string()).unwrap();
    let reply = header(engine);
    assert_eq!(reply["id"], id);
    reply
}

fn notebook(source: &str) -> Value {
    json!({"cells": [{"id": 1, "mode": "js", "value": source}]})
}

#[test]
fn inspection_reports_cell_definitions_without_evaluating() {
    let engine = offline();
    let reply = request(
        &engine,
        "1",
        "inspect",
        json!({"source": notebook("throw new Error('unused'); const x = 3"), "options": {}}),
    );
    assert_eq!(reply["result"]["cells"][0]["defines"], json!(["x"]));
    engine.close().unwrap();
    assert!(engine.is_closed());
}

#[test]
fn close_terminates_a_busy_isolate() {
    let engine = offline();
    // The cell starts evaluating after the open reply and never yields.
    let opened = request(
        &engine,
        "1",
        "open",
        json!({"source": notebook("while (true) {} const done = 1"), "options": {"selection": [0]}}),
    );
    assert!(opened.get("result").is_some(), "{opened}");
    let started = Instant::now();
    engine.close().unwrap();
    assert!(started.elapsed() < Duration::from_secs(5));
    assert_eq!(engine.send(String::from("{}")), Err(Error::Closed));
}

#[test]
fn offline_engines_reject_remote_imports() {
    let engine = offline();
    let opened = request(
        &engine,
        "1",
        "open",
        json!({
            "source": notebook("const {a} = await import('https://example.com/a.js')"),
            "options": {"selection": [0]},
        }),
    );
    assert!(opened.get("result").is_some(), "{opened}");
    let read = request(
        &engine,
        "2",
        "read",
        json!({"selector": {"name": "a"}, "options": {"format": "python"}}),
    );
    let failure = read["error"].to_string();
    assert!(
        failure.contains("Requires net access to \\\"example.com:443\\\""),
        "{failure}"
    );
    engine.close().unwrap();
}

#[test]
fn streamed_webassembly_compiles_and_reports_invalid_responses() {
    let engine = offline();
    let opened = request(
        &engine,
        "1",
        "open",
        json!({
            "source": notebook(
                "const empty = 'base64,AGFzbQEAAAA=';
                const {instance} = await WebAssembly.instantiateStreaming(fetch(`data:application/wasm;${empty}`));
                const failure = await WebAssembly.compileStreaming(fetch(`data:text/plain;${empty}`)).catch(String);
                const result = [Object.keys(instance.exports).length, failure];"
            ),
            "options": {"selection": [0]},
        }),
    );
    assert!(opened.get("result").is_some(), "{opened}");
    let read = request(
        &engine,
        "2",
        "read",
        json!({"selector": {"name": "result"}, "options": {"format": "python"}}),
    );
    assert_eq!(
        read["result"]["data"],
        json!([
            0,
            "TypeError: WebAssembly response has the content type text/plain"
        ])
    );
    engine.close().unwrap();
}

#[test]
fn intl_formats_and_sorts_with_locale_data() {
    let engine = offline();
    let opened = request(
        &engine,
        "1",
        "open",
        json!({
            "source": notebook(
                "const number = new Intl.NumberFormat('de-DE').format(1234567.5);
                const month = new Intl.DateTimeFormat('hu-HU', {month: 'long', timeZone: 'UTC'}).format(new Date(0));
                const letters = ['z', 'ő', 'o', 'p'].sort(new Intl.Collator('hu').compare).join('');
                const result = [number, month, letters];"
            ),
            "options": {"selection": [0]},
        }),
    );
    assert!(opened.get("result").is_some(), "{opened}");
    let read = request(
        &engine,
        "2",
        "read",
        json!({"selector": {"name": "result"}, "options": {"format": "python"}}),
    );
    assert_eq!(
        read["result"]["data"],
        json!(["1.234.567,5", "január", "oőpz"])
    );
    engine.close().unwrap();
}

/// Evaluate `const result = …` offline and return the reply that reads it.
fn read_result(engine: &Engine, source: &str) -> Value {
    let opened = request(
        engine,
        "open",
        "open",
        json!({"source": notebook(source), "options": {"selection": [0]}}),
    );
    assert!(opened.get("result").is_some(), "{opened}");
    request(
        engine,
        "read",
        "read",
        json!({"selector": {"name": "result"}, "options": {"format": "python"}}),
    )
}

#[test]
fn modules_load_from_blob_urls() {
    let engine = offline();
    let read = read_result(
        &engine,
        "const url = URL.createObjectURL(new Blob(['export default 42']));
         const {default: result} = await import(url);",
    );
    assert_eq!(read["result"]["data"], json!(42));
    engine.close().unwrap();
}

#[test]
fn workers_share_blob_urls_and_the_network_policy() {
    let engine = offline();
    let read = read_result(
        &engine,
        "const url = (code) => URL.createObjectURL(new Blob([code]));
         const library = url('var library = 7');
         const worker = new Worker(url(`
           importScripts('${library}');
           const request = new XMLHttpRequest();
           request.open('GET', '${url('0123456789')}', false);
           request.setRequestHeader('Range', 'bytes=2-4');
           request.send();
           let failure;
           try { importScripts('https://example.com/a.js'); } catch (error) { failure = error.message; }
           postMessage([library, request.status, request.responseText, failure]);
         `));
         const result = await new Promise((resolve) => { worker.onmessage = ({data}) => resolve(data); });",
    );
    assert_eq!(
        read["result"]["data"],
        json!([7, 206, "234", "Requires net access to \"example.com:443\""])
    );
    engine.close().unwrap();
}

#[test]
fn close_stops_busy_workers() {
    let engine = offline();
    let read = read_result(
        &engine,
        "new Worker(URL.createObjectURL(new Blob(['while (true) {}'])));
         const result = 'started';",
    );
    assert_eq!(read["result"]["data"], json!("started"));
    let started = Instant::now();
    engine.close().unwrap();
    assert!(started.elapsed() < Duration::from_secs(5));
}

#[test]
fn heap_exhaustion_stops_only_the_isolate() {
    let mut options = EngineOptions::new(Network::Hosts(vec![]));
    options.memory_bytes = 128 * 1024 * 1024;
    let engine = Engine::start(options).unwrap();
    assert_eq!(header(&engine), json!({"type": "ready", "protocol": 1}));
    let source = "const rows = [JSON.parse(`[${'[1,[2]],'.repeat(2e6)}0]`)]; for (;;) rows.push([rows.length])";
    engine
        .send(
            json!({
                "type": "request",
                "id": "open",
                "operation": "open",
                "source": notebook(source),
                "options": {"selection": [0]},
            })
            .to_string(),
        )
        .unwrap();
    let failure = loop {
        match engine.receive(Some(WAIT)) {
            Ok(Some(_)) => {}
            Ok(None) => panic!("the engine neither answered nor stopped"),
            Err(error) => break error,
        }
    };
    assert_eq!(failure, Error::Memory);
}
