use std::{
    env, fs,
    io::{BufRead, BufReader},
    path::PathBuf,
    process::{Child, Command, Stdio},
    sync::{mpsc, Mutex},
    thread,
    time::Duration,
};

use tauri::Manager;

pub(crate) struct ApiRuntime {
    child: Mutex<Child>,
    base_url: String,
}

impl ApiRuntime {
    pub(crate) fn start(handle: &tauri::AppHandle) -> Result<Self, String> {
        let data_dir = handle
            .path()
            .app_data_dir()
            .map_err(|error| format!("Could not locate local app data: {error}"))?;
        fs::create_dir_all(&data_dir)
            .map_err(|error| format!("Could not create local app data: {error}"))?;

        let bundled = handle.path().resource_dir().ok().map(|path| {
            path.join("binaries").join(if cfg!(windows) {
                "coworker-api.exe"
            } else {
                "coworker-api"
            })
        });
        let sidecar = env::var_os("COWORKER_API_EXECUTABLE")
            .map(PathBuf::from)
            .or_else(|| bundled.filter(|path| path.is_file()));
        let repository_root = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../..");
        let venv_python = repository_root.join(if cfg!(windows) {
            ".venv/Scripts/python.exe"
        } else {
            ".venv/bin/python"
        });

        let mut command = if let Some(path) = sidecar {
            Command::new(path)
        } else {
            let python_path = if venv_python.is_file() {
                venv_python
            } else {
                PathBuf::from(if cfg!(windows) { "python" } else { "python3" })
            };
            let mut python = Command::new(python_path);
            python
                .args(["-m", "coworker.api"])
                .current_dir(repository_root);
            python
        };
        let mut child = command
            .env("COWORKER_APP_DATA_DIR", &data_dir)
            .env("COWORKER_API_PORT", "0")
            .stdout(Stdio::piped())
            .stderr(Stdio::inherit())
            .spawn()
            .map_err(|error| format!("Could not start the local Coworker API: {error}"))?;

        let stdout = child
            .stdout
            .take()
            .ok_or_else(|| "The local API did not expose a readiness stream.".to_string())?;
        let (sender, receiver) = mpsc::channel();
        thread::spawn(move || {
            for line in BufReader::new(stdout).lines() {
                if sender.send(line).is_err() {
                    break;
                }
            }
        });

        let mut ready_port = None;
        for _ in 0..600 {
            match receiver.recv_timeout(Duration::from_millis(50)) {
                Ok(Ok(line)) => {
                    if let Some(port) = line.strip_prefix("COWORKER_READY:") {
                        ready_port = Some(port.to_string());
                        break;
                    }
                    println!("{line}");
                }
                Ok(Err(error)) => {
                    let _ = child.kill();
                    let _ = child.wait();
                    return Err(format!("Could not read API startup: {error}"));
                }
                Err(mpsc::RecvTimeoutError::Disconnected) => break,
                Err(mpsc::RecvTimeoutError::Timeout) => {
                    if let Some(status) = child
                        .try_wait()
                        .map_err(|error| format!("Could not check API startup: {error}"))?
                    {
                        return Err(format!(
                            "The Coworker API exited before becoming ready ({status})."
                        ));
                    }
                }
            }
        }

        let Some(port) = ready_port else {
            let _ = child.kill();
            let _ = child.wait();
            return Err("The Coworker API did not become ready in 30 seconds.".to_string());
        };

        thread::spawn(move || {
            for line in receiver {
                match line {
                    Ok(line) => println!("{line}"),
                    Err(error) => eprintln!("Could not read API output: {error}"),
                }
            }
        });

        Ok(Self {
            child: Mutex::new(child),
            base_url: format!("http://127.0.0.1:{port}"),
        })
    }

    pub(crate) fn base_url(&self) -> &str {
        &self.base_url
    }

    pub(crate) fn stop(&self) {
        match self.child.lock() {
            Ok(mut child) => match child.try_wait() {
                Ok(Some(_)) => {}
                Ok(None) => {
                    if let Err(error) = child.kill() {
                        eprintln!("Could not stop the Coworker API: {error}");
                        return;
                    }
                    if let Err(error) = child.wait() {
                        eprintln!("Could not wait for the Coworker API to stop: {error}");
                    }
                }
                Err(error) => eprintln!("Could not check the Coworker API process: {error}"),
            },
            Err(error) => eprintln!("Could not access the Coworker API process: {error}"),
        }
    }
}
