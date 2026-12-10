#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod ipc;

use ipc::{discover, Wire, WireError};
use serde_json::{json, Value};
use std::{thread, time::Duration};
use tauri::{AppHandle, Emitter};

const ALLOWED: &[&str] = &[
    "ping",
    "list_chains",
    "get_chain",
    "get_status",
    "tail_log",
    "get_history",
    "run_chain",
    "stop_chain",
    "create_chain",
    "update_chain",
    "delete_chain",
    "validate_chain",
    "check_code",
];

#[tauri::command]
async fn aris_request(cmd: String, args: Value) -> Result<Value, WireError> {
    if !ALLOWED.contains(&cmd.as_str()) || !args.is_object() {
        return Err(WireError::new("bad_args", "此工作台不支持该请求。"));
    }
    // Each command has its own reply socket. A lost reply never retries a write.
    tauri::async_runtime::spawn_blocking(move || {
        let mut wire = discover()?;
        wire.timeout(Some(Duration::from_secs(15)))?;
        wire.call(&cmd, args, |_| {})
    })
    .await
    .map_err(|_| WireError::new("internal", "本地通信任务意外结束。"))?
}

fn relay(app: &AppHandle, wire: &mut Wire) -> Result<(), WireError> {
    wire.timeout(Some(Duration::from_secs(5)))?;
    wire.call(
        "subscribe",
        json!({"events":["log","status","run","chains_changed","notice"]}),
        |v| {
            let _ = app.emit("aris-event", v);
        },
    )?;
    wire.timeout(None)?;
    let _ = app.emit("aris-connection", json!({"connected":true}));
    loop {
        let value = wire.read()?;
        if value.get("event").and_then(Value::as_str).is_some() {
            let _ = app.emit("aris-event", value);
        }
    }
}

fn main() {
    tauri::Builder::default()
        .invoke_handler(tauri::generate_handler![aris_request])
        .setup(|app| {
            let handle = app.handle().clone();
            thread::Builder::new()
                .name("aris-subscription".into())
                .spawn(move || loop {
                    if let Err(error) = discover().and_then(|mut wire| relay(&handle, &mut wire)) {
                        let _ = handle.emit(
                            "aris-connection",
                            json!({"connected":false,"message":error.message}),
                        );
                    }
                    thread::sleep(Duration::from_secs(2));
                })?;
            Ok(())
        })
        .run(tauri::generate_context!())
        .expect("无法启动 ArisUI，请检查 WebView2 运行时");
}
