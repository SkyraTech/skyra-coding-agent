//! Native user-selected folder. No shell, console or renderer-supplied path is used.
#[cfg(windows)]
pub fn choose(owner: isize) -> Result<Option<String>, String> {
    use std::sync::atomic::{AtomicBool, Ordering};
    static OPEN: AtomicBool = AtomicBool::new(false);
    if OPEN.swap(true, Ordering::SeqCst) {
        return Err("Folder selection is already open".to_owned());
    }
    struct Gate;
    impl Drop for Gate {
        fn drop(&mut self) {
            OPEN.store(false, Ordering::SeqCst);
        }
    }
    let _gate = Gate;
    use windows::Win32::System::Com::{
        CoCreateInstance, CoInitializeEx, CoTaskMemFree, CoUninitialize, CLSCTX_INPROC_SERVER,
        COINIT_APARTMENTTHREADED,
    };
    use windows::Win32::UI::Shell::{
        FileOpenDialog, IFileOpenDialog, FOS_FORCEFILESYSTEM, FOS_PATHMUSTEXIST, FOS_PICKFOLDERS,
        SIGDN_FILESYSPATH,
    };
    // A dedicated STA thread avoids Tauri's main-thread apartment ownership.
    std::thread::spawn(move || unsafe {
        CoInitializeEx(None, COINIT_APARTMENTTHREADED)
            .ok()
            .map_err(|_| "Unable to initialize folder selection".to_owned())?;
        struct Apartment;
        impl Drop for Apartment {
            fn drop(&mut self) {
                unsafe { CoUninitialize() }
            }
        }
        let _apartment = Apartment;
        let run = || -> windows::core::Result<Option<String>> {
            let dialog: IFileOpenDialog =
                CoCreateInstance(&FileOpenDialog, None, CLSCTX_INPROC_SERVER)?;
            dialog.SetOptions(
                dialog.GetOptions()? | FOS_PICKFOLDERS | FOS_FORCEFILESYSTEM | FOS_PATHMUSTEXIST,
            )?;
            dialog.SetTitle(windows::core::w!("Choose a project folder — Skyra Code"))?;
            let parent = windows::Win32::Foundation::HWND(owner as *mut std::ffi::c_void);
            if let Err(e) = dialog.Show(Some(parent)) {
                if e.code().0 == 0x800704C7u32 as i32 {
                    return Ok(None);
                }
                return Err(e);
            }
            let name = dialog.GetResult()?.GetDisplayName(SIGDN_FILESYSPATH)?;
            let result = name.to_string();
            CoTaskMemFree(Some(name.0.cast()));
            Ok(Some(result?))
        };
        run().map_err(|_| "Unable to select the project folder".to_owned())
    })
    .join()
    .map_err(|_| "Folder selection interrupted".to_owned())?
}

#[cfg(not(windows))]
pub fn choose(_owner: isize) -> Result<Option<String>, String> {
    Err("Native folder selection requires Windows".to_owned())
}
