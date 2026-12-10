mod commands;
mod ipc;

use commands::IpcState;
use ipc::IpcClient;
use std::sync::Mutex;
use tracing_subscriber::EnvFilter;

fn main() {
    tracing_subscriber::fmt()
        .with_env_filter(
            EnvFilter::try_from_default_env().unwrap_or_else(|_| EnvFilter::new("info")),
        )
        .init();

    tauri::Builder::default()
        .plugin(tauri_plugin_shell::init())
        .manage(IpcState::new(Mutex::new(IpcClient::new())))
        .invoke_handler(tauri::generate_handler![
            commands::connect,
            commands::disconnect,
            commands::ipc_command,
        ])
        .run(tauri::generate_context!())
        .expect("Error while running Tauri application");
}
