//! Bytes are saved only after an explicit native Save As choice; no renderer path.
pub fn valid_name(name: &str) -> bool {
    matches!(
        name,
        "original.docx"
            | "output.docx"
            | "output.pdf"
            | "content.md"
            | "content.json"
            | "document.json"
    ) || (1..=10).any(|page| name == format!("preview-{page:03}.png"))
}

#[cfg(any(windows, test))]
fn write_new(path: &std::path::Path, name: &str, bytes: &[u8]) -> Result<(), String> {
    use std::io::Write;
    if !valid_name(name)
        || bytes.is_empty()
        || bytes.len() > 24_000_000
        || path.extension() != std::path::Path::new(name).extension()
    {
        return Err("Invalid document output or extension".into());
    }
    let mut file = std::fs::OpenOptions::new()
        .write(true)
        .create_new(true)
        .open(path)
        .map_err(|_| "Choose a new filename; existing files are preserved".to_owned())?;
    file.write_all(bytes)
        .and_then(|_| file.sync_all())
        .map_err(|_| "Document save failed; a partial file may remain".to_owned())
}

#[cfg(windows)]
pub fn save(owner: isize, name: String, bytes: Vec<u8>) -> Result<bool, String> {
    use std::sync::atomic::{AtomicBool, Ordering};
    use windows::Win32::System::Com::{
        CoCreateInstance, CoInitializeEx, CoTaskMemFree, CoUninitialize, CLSCTX_INPROC_SERVER,
        COINIT_APARTMENTTHREADED,
    };
    use windows::Win32::UI::Shell::{
        FileSaveDialog, IFileSaveDialog, FOS_FORCEFILESYSTEM, FOS_PATHMUSTEXIST, SIGDN_FILESYSPATH,
    };
    static OPEN: AtomicBool = AtomicBool::new(false);
    if !valid_name(&name) || bytes.is_empty() || bytes.len() > 24_000_000 {
        return Err("Invalid document output".into());
    }
    if OPEN.swap(true, Ordering::SeqCst) {
        return Err("A document save dialog is already open".into());
    }
    struct Gate;
    impl Drop for Gate {
        fn drop(&mut self) {
            OPEN.store(false, Ordering::SeqCst);
        }
    }
    let _gate = Gate;
    std::thread::spawn(move || unsafe {
        CoInitializeEx(None, COINIT_APARTMENTTHREADED)
            .ok()
            .map_err(|_| "Unable to open document save dialog".to_owned())?;
        struct Apartment;
        impl Drop for Apartment {
            fn drop(&mut self) {
                unsafe { CoUninitialize() }
            }
        }
        let _apartment = Apartment;
        let choose = || -> windows::core::Result<Option<String>> {
            let dialog: IFileSaveDialog =
                CoCreateInstance(&FileSaveDialog, None, CLSCTX_INPROC_SERVER)?;
            dialog.SetOptions(dialog.GetOptions()? | FOS_FORCEFILESYSTEM | FOS_PATHMUSTEXIST)?;
            let filename = windows::core::HSTRING::from(&name);
            dialog.SetFileName(&filename)?;
            dialog.SetTitle(windows::core::w!("Save document — Skyra Code"))?;
            let parent = windows::Win32::Foundation::HWND(owner as *mut std::ffi::c_void);
            if let Err(error) = dialog.Show(Some(parent)) {
                if error.code().0 == 0x800704C7u32 as i32 {
                    return Ok(None);
                }
                return Err(error);
            }
            let selected = dialog.GetResult()?.GetDisplayName(SIGDN_FILESYSPATH)?;
            let path = selected.to_string();
            CoTaskMemFree(Some(selected.0.cast()));
            Ok(Some(path?))
        };
        let Some(path) = choose().map_err(|_| "Unable to choose document location".to_owned())?
        else {
            return Ok(false);
        };
        let path = std::path::PathBuf::from(path);
        write_new(&path, &name, &bytes)?;
        Ok(true)
    })
    .join()
    .map_err(|_| "Document save interrupted".to_owned())?
}

#[cfg(not(windows))]
pub fn save(_owner: isize, _name: String, _bytes: Vec<u8>) -> Result<bool, String> {
    Err("Document saving requires Windows".into())
}

#[cfg(test)]
mod tests {
    #[test]
    fn saves_exact_bytes_and_preserves_existing_files() {
        let nonce = std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .unwrap()
            .as_nanos();
        let root = std::path::Path::new(env!("CARGO_MANIFEST_DIR"))
            .join(format!("../../../.runtime/native-save-test-{nonce}"));
        std::fs::create_dir_all(&root).unwrap();
        let file = root.join("chosen.docx");
        super::write_new(&file, "output.docx", b"synthetic exact bytes").unwrap();
        assert!(super::write_new(&file, "output.docx", b"replacement").is_err());
        assert_eq!(std::fs::read(&file).unwrap(), b"synthetic exact bytes");
        assert!(super::write_new(&root.join("program.exe"), "output.docx", b"bytes").is_err());
        assert!(!root.join("program.exe").exists());
        std::fs::remove_file(file).unwrap();
        std::fs::remove_dir(root).unwrap();
    }
    #[test]
    fn names_never_accept_paths_or_programs() {
        assert!(super::valid_name("output.docx"));
        for name in [
            "../output.docx",
            "C:/output.docx",
            "output.exe",
            "preview-011.png",
            "output.docx:stream",
        ] {
            assert!(!super::valid_name(name));
        }
    }
}
