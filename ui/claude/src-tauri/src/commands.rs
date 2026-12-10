use crate::ipc::IpcClient;
use serde_json::Value;
use std::sync::Mutex;
use tauri::State;

pub type IpcState = Mutex<IpcClient>;

/// 连接到后端
#[tauri::command]
pub async fn connect(state: State<'_, IpcState>) -> Result<Value, String> {
    let mut client = state.lock().map_err(|e| e.to_string())?;
    client.connect().map_err(|e| e.to_string())?;
    Ok(serde_json::json!({ "ok": true }))
}

/// 断开连接
#[tauri::command]
pub async fn disconnect(state: State<'_, IpcState>) -> Result<(), String> {
    let mut client = state.lock().map_err(|e| e.to_string())?;
    client.disconnect();
    Ok(())
}

/// 发送 IPC 命令
#[tauri::command]
pub async fn ipc_command(
    state: State<'_, IpcState>,
    cmd: String,
    args: Value,
) -> Result<Value, String> {
    let mut client = state.lock().map_err(|e| e.to_string())?;
    client
        .send_command(&cmd, args)
        .map_err(|e| e.to_string())
}
