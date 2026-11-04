#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]
#[cfg(all(not(debug_assertions), not(feature = "custom-protocol")))]
compile_error!("Release builds must bundle the frontend: build with --features custom-protocol.");
use skyra_native_transport::{Bridge, BridgeError, ServiceRequest};
use tauri::{Manager, State};
mod document_save;
mod folder;

#[tauri::command]
async fn save_document_output(
    window: tauri::WebviewWindow,
    name: String,
    bytes: Vec<u8>,
) -> Result<bool, String> {
    if !document_save::valid_name(&name) || bytes.is_empty() || bytes.len() > 24_000_000 {
        return Err("Invalid document output".into());
    }
    #[cfg(windows)]
    let owner = window
        .hwnd()
        .map_err(|_| "Unable to identify the application window".to_owned())?
        .0 as isize;
    #[cfg(not(windows))]
    let owner = {
        let _ = window;
        0
    };
    tauri::async_runtime::spawn_blocking(move || document_save::save(owner, name, bytes))
        .await
        .map_err(|_| "Document save interrupted".to_owned())?
}

#[tauri::command]
async fn choose_project_folder(window: tauri::WebviewWindow) -> Result<Option<String>, String> {
    #[cfg(windows)]
    let owner = window
        .hwnd()
        .map_err(|_| "Unable to identify the Skyra Code window".to_owned())?
        .0 as isize;
    #[cfg(not(windows))]
    let owner = {
        let _ = window;
        0
    };
    tauri::async_runtime::spawn_blocking(move || folder::choose(owner))
        .await
        .map_err(|_| "Folder selection interrupted".to_owned())?
}

#[tauri::command]
async fn service_request(
    request: ServiceRequest,
    state: State<'_, Bridge>,
) -> Result<serde_json::Value, BridgeError> {
    state.dispatch(request).await
}
#[tauri::command]
fn connection_status(state: State<'_, Bridge>) -> serde_json::Value {
    state.status()
}

fn main() {
    tauri::Builder::default()
        .plugin(tauri_plugin_single_instance::init(|app, _, _| {
            if let Some(window) = app.get_webview_window("main") {
                let _ = window.unminimize();
                let _ = window.show();
                let _ = window.set_focus();
            }
        }))
        .manage(Bridge::load())
        .invoke_handler(tauri::generate_handler![
            service_request,
            connection_status,
            choose_project_folder,
            save_document_output
        ])
        .run(tauri::generate_context!())
        .expect("Unable to start Skyra Code");
}
