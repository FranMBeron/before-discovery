//! Win32 locks use a stable file, not a directory handle or the replaced snapshot.
use super::{UNAVAILABLE, UNSAFE};
use std::fs::{File, OpenOptions};
use std::os::windows::{ffi::OsStrExt, fs::OpenOptionsExt, io::AsRawHandle};
use std::path::Path;
use windows_sys::Win32::Storage::FileSystem::{
    GetFileInformationByHandle, MoveFileExW, BY_HANDLE_FILE_INFORMATION,
    FILE_ATTRIBUTE_REPARSE_POINT, FILE_FLAG_OPEN_REPARSE_POINT, FILE_SHARE_READ,
    FILE_SHARE_WRITE, MOVEFILE_REPLACE_EXISTING, MOVEFILE_WRITE_THROUGH,
};

pub fn check_attrs(attrs: u32) -> Result<(), String> {
    if attrs & FILE_ATTRIBUTE_REPARSE_POINT != 0 { return Err(UNSAFE.into()); }
    Ok(())
}

pub fn open(path: &Path, lock: bool) -> Result<File, String> {
    let file = OpenOptions::new().read(true).write(lock).create(lock)
        .share_mode(FILE_SHARE_READ | FILE_SHARE_WRITE)
        .custom_flags(FILE_FLAG_OPEN_REPARSE_POINT).open(path).map_err(|_| UNAVAILABLE)?;
    let mut info = std::mem::MaybeUninit::<BY_HANDLE_FILE_INFORMATION>::uninit();
    // The owned handle stays open, and the structure is read only on success.
    if unsafe { GetFileInformationByHandle(file.as_raw_handle(), info.as_mut_ptr()) } == 0 {
        return Err(UNAVAILABLE.into());
    }
    let info = unsafe { info.assume_init() };
    check_attrs(info.dwFileAttributes)?;
    if info.nNumberOfLinks != 1 { return Err(UNSAFE.into()); }
    Ok(file)
}

pub fn replace(from: &Path, to: &Path) -> Result<(), String> {
    let wide = |p: &Path| p.as_os_str().encode_wide().chain(Some(0)).collect::<Vec<_>>();
    let (from, to) = (wide(from), wide(to));
    let flags = MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH;
    // Both terminated buffers live through the synchronous same-directory move.
    if unsafe { MoveFileExW(from.as_ptr(), to.as_ptr(), flags) } == 0 {
        return Err(UNAVAILABLE.into());
    }
    Ok(())
}

#[test]
fn rejects_reparse_attributes() {
    assert!(check_attrs(FILE_ATTRIBUTE_REPARSE_POINT | 0x20).is_err());
    assert!(check_attrs(0x20).is_ok());
}
