//! The floating recorder window, its tray icon and the global start/stop hotkey.
//!
//! The recorder is meant to be *permanent*:
//!   * closing it (Alt+F4) only hides it; the tray menu brings it back,
//!   * closing the main window sends the app to the tray instead of quitting,
//!   * its position is remembered between runs (and ignored if that spot is no longer on a screen),
//!   * "Start with Windows" in the tray launches the app hidden at login with the recorder showing.
//!
//! The window is a second webview of the same app (it loads the same frontend with
//! `?window=widget`), so it shares the local API with the main window. Recording logic stays
//! in the API; the widget is told to start/stop through the `activity-toggle` event.

use std::{
    fs,
    path::PathBuf,
    sync::atomic::{AtomicI32, AtomicU64, Ordering},
    thread,
    time::{Duration, SystemTime, UNIX_EPOCH},
};

use tauri::{
    menu::{CheckMenuItem, Menu, MenuItem},
    tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent},
    AppHandle, Emitter, Manager, PhysicalPosition, WebviewUrl, WebviewWindow, WebviewWindowBuilder,
    WindowEvent,
};
use tauri_plugin_autostart::ManagerExt as _;
use tauri_plugin_global_shortcut::{Code, GlobalShortcutExt, Modifiers, Shortcut, ShortcutState};

const WIDGET: &str = "widget";
const MAIN: &str = "main";
const WIDTH: f64 = 340.0;
const HEIGHT: f64 = 68.0;
const MIN_HEIGHT: f64 = 56.0;
const MAX_HEIGHT: f64 = 420.0;
/// Passed by the login entry so the app starts in the tray instead of opening the big window.
pub(crate) const BACKGROUND_ARG: &str = "--background";

static MOVE_GENERATION: AtomicU64 = AtomicU64::new(0);
/// Where the widget's bottom edge should stay when it changes height. Set from a trusted source
/// (creation, or the user dragging), never recomputed from possibly stale window reads.
static ANCHOR_BOTTOM: AtomicI32 = AtomicI32::new(i32::MIN);
/// When we last moved/resized the window ourselves, so those Moved events are not mistaken for a drag.
static LAST_PROGRAMMATIC_MS: AtomicU64 = AtomicU64::new(0);

fn now_ms() -> u64 {
    SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_millis() as u64).unwrap_or(0)
}

fn hotkey() -> Shortcut {
    Shortcut::new(Some(Modifiers::CONTROL | Modifiers::ALT), Code::KeyR)
}

pub(crate) fn plugin() -> tauri::plugin::TauriPlugin<tauri::Wry> {
    let key = hotkey();
    tauri_plugin_global_shortcut::Builder::new()
        .with_handler(move |app, shortcut, event| {
            if event.state() == ShortcutState::Pressed && shortcut == &key {
                toggle_recording(app);
            }
        })
        .build()
}

pub(crate) fn autostart_plugin() -> tauri::plugin::TauriPlugin<tauri::Wry> {
    tauri_plugin_autostart::init(
        tauri_plugin_autostart::MacosLauncher::LaunchAgent,
        Some(vec![BACKGROUND_ARG]),
    )
}

pub(crate) fn setup(app: &AppHandle) -> tauri::Result<()> {
    create_window(app)?;
    create_tray(app)?;
    // A taken hotkey must not stop the app from starting; the widget button still works.
    if let Err(error) = app.global_shortcut().register(hotkey()) {
        eprintln!("Could not register Ctrl+Alt+R for the recorder: {error}");
    }
    if std::env::args().any(|arg| arg == BACKGROUND_ARG) {
        if let Some(main) = app.get_webview_window(MAIN) {
            let _ = main.hide();
        }
    }
    Ok(())
}

/// Main window: the X button hides to the tray so the recorder and background work keep going.
/// Use the tray's "Quit Coworker" to really exit.
pub(crate) fn on_window_event(window: &tauri::Window, event: &WindowEvent) {
    if window.label() == MAIN {
        if let WindowEvent::CloseRequested { api, .. } = event {
            api.prevent_close();
            let _ = window.hide();
        }
    }
}

fn position_file(app: &AppHandle) -> Option<PathBuf> {
    app.path().app_data_dir().ok().map(|dir| dir.join("widget-position.txt"))
}

fn save_position(app: &AppHandle, x: i32, y: i32) {
    if let Some(path) = position_file(app) {
        if let Some(parent) = path.parent() {
            let _ = fs::create_dir_all(parent);
        }
        let _ = fs::write(path, format!("{x},{y}"));
    }
}

fn saved_position(app: &AppHandle) -> Option<(i32, i32)> {
    let text = fs::read_to_string(position_file(app)?).ok()?;
    let (x, y) = text.trim().split_once(',')?;
    Some((x.parse().ok()?, y.parse().ok()?))
}

/// Is a point (the widget's top-left plus a margin) on any connected screen?
fn on_some_screen(app: &AppHandle, x: i32, y: i32) -> bool {
    app.available_monitors()
        .unwrap_or_default()
        .iter()
        .any(|monitor| {
            let origin = monitor.position();
            let size = monitor.size();
            let (px, py) = (x + 40, y + 20);
            px >= origin.x
                && py >= origin.y
                && px < origin.x + size.width as i32
                && py < origin.y + size.height as i32
        })
}

fn create_window(app: &AppHandle) -> tauri::Result<()> {
    let window = WebviewWindowBuilder::new(app, WIDGET, WebviewUrl::App("index.html?window=widget".into()))
        .title("Coworker recorder")
        .inner_size(WIDTH, HEIGHT)
        // Width is pinned: min == max, so nothing can stretch it.
        .min_inner_size(WIDTH, MIN_HEIGHT)
        .max_inner_size(WIDTH, MAX_HEIGHT)
        .resizable(false)
        .maximizable(false)
        .minimizable(false)
        .decorations(false)
        // Opaque on purpose: a transparent WebView2 window leaves stale pixels behind when it
        // resizes or moves. The native shadow gives it a soft edge (and rounded corners on Windows 11).
        .transparent(false)
        .shadow(true)
        .always_on_top(true)
        .skip_taskbar(true)
        .focused(false)
        .build()?;

    match saved_position(app).filter(|(x, y)| on_some_screen(app, *x, *y)) {
        Some((x, y)) => place(&window, x, y)?,
        None => place_default(&window)?,
    }

    let handle = app.clone();
    let tracked = window.clone();
    window.on_window_event(move |event| match event {
        // Alt+F4 / system close: hide, never destroy. The tray menu shows it again.
        WindowEvent::CloseRequested { api, .. } => {
            api.prevent_close();
            let _ = tracked.hide();
        }
        // Remember where the user put it, once they stop dragging.
        WindowEvent::Moved(position) => {
            // Our own repositioning (resize anchoring, recovery) is not the user dragging.
            if now_ms().saturating_sub(LAST_PROGRAMMATIC_MS.load(Ordering::SeqCst)) > 700 {
                remember_position(&handle, &tracked, *position);
            }
        }
        _ => {}
    });
    Ok(())
}

fn remember_position(app: &AppHandle, window: &WebviewWindow, position: PhysicalPosition<i32>) {
    // Windows reports (-32000, -32000) for minimised/hidden windows, and a dragged-away window can
    // end up anywhere: only ever remember a spot that is actually on a screen.
    if !on_some_screen(app, position.x, position.y) {
        return;
    }
    let generation = MOVE_GENERATION.fetch_add(1, Ordering::SeqCst) + 1;
    let app = app.clone();
    let window = window.clone();
    thread::spawn(move || {
        thread::sleep(Duration::from_millis(600));
        if MOVE_GENERATION.load(Ordering::SeqCst) == generation {
            if let Ok(current) = window.outer_position() {
                if on_some_screen(&app, current.x, current.y) {
                    save_position(&app, current.x, current.y);
                    if let Ok(size) = window.outer_size() {
                        ANCHOR_BOTTOM.store(current.y + size.height as i32, Ordering::SeqCst);
                    }
                }
            }
        }
    });
}

/// Move the window ourselves and remember its bottom edge as the resize anchor.
fn place(window: &WebviewWindow, x: i32, y: i32) -> tauri::Result<()> {
    LAST_PROGRAMMATIC_MS.store(now_ms(), Ordering::SeqCst);
    window.set_position(PhysicalPosition::new(x, y))?;
    let height = window.outer_size().map(|size| size.height as i32).unwrap_or(0);
    ANCHOR_BOTTOM.store(y + height, Ordering::SeqCst);
    Ok(())
}

/// Bottom-right of the primary monitor, above the taskbar.
fn place_default(window: &WebviewWindow) -> tauri::Result<()> {
    let monitor = match window.primary_monitor()? {
        Some(monitor) => monitor,
        None => return Ok(()),
    };
    let scale = monitor.scale_factor();
    let origin = monitor.position();
    let size = monitor.size();
    let x = origin.x as f64 + size.width as f64 - (WIDTH + 24.0) * scale;
    let y = origin.y as f64 + size.height as f64 - (HEIGHT + 72.0) * scale;
    place(window, x.max(origin.x as f64) as i32, y.max(origin.y as f64) as i32)
}

/// If the recorder ended up somewhere unreachable (display unplugged, bad saved spot), bring it back.
fn ensure_on_screen(app: &AppHandle, window: &WebviewWindow) {
    let visible = window
        .outer_position()
        .map(|position| on_some_screen(app, position.x, position.y))
        .unwrap_or(false);
    if !visible {
        let _ = place_default(window);
    }
}

/// Resize to fit the card, growing upward from the remembered bottom edge. Called by the page
/// when its content height changes.
///
/// The width is ALWAYS the fixed `WIDTH` (never read back from the window), and the bottom edge
/// comes from `ANCHOR_BOTTOM`. Feeding measured sizes back in is what made an earlier version
/// grow without limit: resizing changes the page's size, which asks for another resize.
pub(crate) fn resize(app: &AppHandle, height: f64) -> Result<(), String> {
    let window = app
        .get_webview_window(WIDGET)
        .ok_or_else(|| "recorder window is not open".to_string())?;
    let scale = window.scale_factor().map_err(|e| e.to_string())?;
    let inner = window.inner_size().map_err(|e| e.to_string())?;
    let outer = window.outer_size().map_err(|e| e.to_string())?;
    let position = window.outer_position().map_err(|e| e.to_string())?;

    let width_px = (WIDTH * scale).round() as u32;
    let height_px = (height.clamp(MIN_HEIGHT, MAX_HEIGHT) * scale).round() as i32;
    // Non-client area (invisible border) so the *outer* bottom edge lands on the anchor.
    let frame = (outer.height as i32 - inner.height as i32).clamp(0, 40);
    let total = height_px + frame;

    let mut anchor = ANCHOR_BOTTOM.load(Ordering::SeqCst);
    if anchor == i32::MIN {
        anchor = position.y + outer.height as i32;
    }
    let mut y = anchor - total;
    if let Ok(Some(monitor)) = window.current_monitor() {
        let top = monitor.position().y;
        let bottom = top + monitor.size().height as i32;
        y = y.clamp(top, (bottom - total).max(top));
    }
    if inner.width == width_px && inner.height as i32 == height_px && y == position.y {
        return Ok(());
    }
    LAST_PROGRAMMATIC_MS.store(now_ms(), Ordering::SeqCst);
    window
        .set_size(tauri::PhysicalSize::new(width_px, height_px as u32))
        .map_err(|e| e.to_string())?;
    window
        .set_position(PhysicalPosition::new(position.x, y))
        .map_err(|e| e.to_string())?;
    ANCHOR_BOTTOM.store(y + total, Ordering::SeqCst);
    Ok(())
}

fn create_tray(app: &AppHandle) -> tauri::Result<()> {
    let open = MenuItem::with_id(app, "open", "Open Coworker", true, None::<&str>)?;
    let toggle = MenuItem::with_id(app, "toggle", "Start / stop recording  (Ctrl+Alt+R)", true, None::<&str>)?;
    let recorder = MenuItem::with_id(app, "recorder", "Show / hide recorder", true, None::<&str>)?;
    let reset = MenuItem::with_id(app, "reset", "Bring recorder back to the corner", true, None::<&str>)?;
    let launch_enabled = app.autolaunch().is_enabled().unwrap_or(false);
    let autostart = CheckMenuItem::with_id(app, "autostart", "Start with Windows", true, launch_enabled, None::<&str>)?;
    let quit = MenuItem::with_id(app, "quit", "Quit Coworker", true, None::<&str>)?;
    let menu = Menu::with_items(app, &[&open, &toggle, &recorder, &reset, &autostart, &quit])?;

    let autostart_item = autostart.clone();
    let mut tray = TrayIconBuilder::new()
        .tooltip("Coworker: recorder is always on. Right-click for options.")
        .menu(&menu)
        .show_menu_on_left_click(false)
        .on_tray_icon_event(|tray, event| {
            // Left-click the tray icon to open Coworker; right-click shows the menu.
            if let TrayIconEvent::Click { button: MouseButton::Left, button_state: MouseButtonState::Up, .. } = event {
                show_main(tray.app_handle());
            }
        })
        .on_menu_event(move |app, event| match event.id.as_ref() {
            "open" => show_main(app),
            "toggle" => toggle_recording(app),
            "recorder" => toggle_widget_visibility(app),
            "reset" => reset_widget(app),
            "autostart" => {
                let want = autostart_item.is_checked().unwrap_or(false);
                let result = if want { app.autolaunch().enable() } else { app.autolaunch().disable() };
                if let Err(error) = result {
                    eprintln!("Could not change start-with-Windows: {error}");
                    let _ = autostart_item.set_checked(app.autolaunch().is_enabled().unwrap_or(false));
                }
            }
            "quit" => app.exit(0),
            _ => {}
        });
    // The icon is compiled in, so the tray entry is never blank (the config lists no bundle icons,
    // which leaves the default window icon empty).
    tray = tray.icon(tauri::include_image!("icons/icon.ico"));
    tray.build(app)?;
    Ok(())
}

fn show_main(app: &AppHandle) {
    if let Some(window) = app.get_webview_window(MAIN) {
        let _ = window.show();
        let _ = window.unminimize();
        let _ = window.set_focus();
    }
}

fn show_widget(app: &AppHandle) {
    if let Some(window) = app.get_webview_window(WIDGET) {
        ensure_on_screen(app, &window);
        let _ = window.show();
        let _ = window.set_always_on_top(true);
    }
}

fn reset_widget(app: &AppHandle) {
    if let Some(window) = app.get_webview_window(WIDGET) {
        let _ = place_default(&window);
        let _ = window.show();
        let _ = window.set_always_on_top(true);
        if let Some(path) = position_file(app) {
            let _ = fs::remove_file(path);
        }
    }
}

fn toggle_widget_visibility(app: &AppHandle) {
    if let Some(window) = app.get_webview_window(WIDGET) {
        if window.is_visible().unwrap_or(true) {
            let _ = window.hide();
        } else {
            show_widget(app);
        }
    }
}

fn toggle_recording(app: &AppHandle) {
    // Never record invisibly: the widget must be on screen whenever anything is captured.
    show_widget(app);
    let _ = app.emit_to(WIDGET, "activity-toggle", ());
}
