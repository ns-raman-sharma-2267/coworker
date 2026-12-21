use tauri::State;

use crate::api_runtime::ApiRuntime;

#[tauri::command]
pub(crate) fn api_base_url(runtime: State<'_, ApiRuntime>) -> String {
    runtime.base_url().to_string()
}

/// Resize the floating recorder to fit its content (see `widget::resize`).
#[tauri::command]
pub(crate) fn set_widget_height(app: tauri::AppHandle, height: f64) -> Result<(), String> {
    crate::widget::resize(&app, height)
}
