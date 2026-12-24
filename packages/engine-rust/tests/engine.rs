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
