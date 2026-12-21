mod api_runtime;
mod commands;
mod widget;

use tauri::{Manager, RunEvent};

use crate::api_runtime::ApiRuntime;

pub fn run() {
    let app = tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .plugin(widget::plugin())
        .plugin(widget::autostart_plugin())
        .on_window_event(widget::on_window_event)
        .invoke_handler(tauri::generate_handler![commands::api_base_url, commands::set_widget_height])
        .setup(|app| {
            let runtime = ApiRuntime::start(&app.handle()).map_err(std::io::Error::other)?;
            app.manage(runtime);
            widget::setup(&app.handle())?;
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("failed to build Coworker desktop app");

    app.run(|handle, event| {
        if matches!(event, RunEvent::Exit) {
            if let Some(runtime) = handle.try_state::<ApiRuntime>() {
                runtime.stop();
            }
        }
    });
}
