//! Linux-only, short-lived file broker. The desktop owns interactive consent.
//! Requests arrive on a private stdin pipe, never a network socket.
use anyhow::{bail, ensure, Context, Result};
use serde::Deserialize;
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::{
    env,
    ffi::CString,
    fs::{self, File},
    io::{self, Read, Write},
    os::unix::{
        ffi::OsStrExt,
        fs::{MetadataExt, PermissionsExt},
        io::{AsRawFd, FromRawFd},
    },
    path::{Component, Path, PathBuf},
};
use tempfile::NamedTempFile;

const MAX_FILE: u64 = 512 * 1024;
const MAX_PROJECT: usize = 32 * 1024 * 1024;
const MAX_ITEMS: usize = 4000;

#[derive(Deserialize)]
#[serde(tag = "op", rename_all = "snake_case", deny_unknown_fields)]
enum Request {
    List,
    Read {
        path: PathBuf,
    },
    Find {
        query: String,
    },
    Replace {
        path: PathBuf,
        expected: String,
        text: String,
    },
    Snapshot,
}

#[repr(C)]
struct OpenHow {
    flags: u64,
    mode: u64,
    resolve: u64,
}

fn relative(path: &Path) -> bool {
    !path.as_os_str().is_empty()
        && path.components().all(|component| {
            let Component::Normal(part) = component else {
                return false;
            };
            let Some(name) = part.to_str() else {
                return false;
            };
            let name = name.to_ascii_lowercase();
            !name.starts_with('.')
                && !name.chars().any(char::is_control)
                && ![
                    "target",
                    "node_modules",
                    "__pycache__",
                    "dist",
                    "build",
                    "venv",
                    "id_rsa",
                    "id_ed25519",
                    "credentials",
                    "secrets",
                    "proc",
                    "sys",
                    "dev",
                ]
                .contains(&name.as_str())
                && ![
                    ".key", ".pem", ".p12", ".pfx", ".kdbx", ".env", ".sqlite", ".db", ".gpg",
                ]
                .iter()
                .any(|e| name.ends_with(e))
                && !name.contains("secret")
                && !name.contains("credential")
        })
}

fn open_in(root: &File, path: &Path, dir: bool) -> Result<File> {
    ensure!(relative(path), "Path outside allowed project scope");
    let p = CString::new(path.as_os_str().as_bytes())?;
    // RESOLVE_BENEATH | RESOLVE_NO_SYMLINKS | RESOLVE_NO_XDEV.
    let how = OpenHow {
        flags: (libc::O_RDONLY
            | libc::O_NONBLOCK
            | libc::O_CLOEXEC
            | if dir { libc::O_DIRECTORY } else { 0 }) as u64,
        mode: 0,
        resolve: 0x08 | 0x04 | 0x01,
    };
    // SAFETY: p and how are valid for this synchronous syscall. On success
    // openat2 hands ownership of exactly one new descriptor to File.
    let fd = unsafe {
        libc::syscall(
            libc::SYS_openat2,
            root.as_raw_fd(),
            p.as_ptr(),
            &how,
            std::mem::size_of::<OpenHow>(),
        )
    };
    if fd < 0 {
        return Err(io::Error::last_os_error()).context("Path unavailable or outside scope");
    }
    Ok(unsafe { File::from_raw_fd(fd as i32) })
}

fn file_text(root: &File, path: &Path) -> Result<(String, fs::Metadata)> {
    let f = open_in(root, path, false)?;
    let meta = f.metadata()?;
    ensure!(
        meta.is_file() && meta.nlink() == 1 && meta.len() <= MAX_FILE,
        "Only single-link text files up to 512 KiB are allowed"
    );
    let mut s = String::new();
    f.take(MAX_FILE + 1)
        .read_to_string(&mut s)
        .context("Expected UTF-8 text")?;
    ensure!(
        s.len() <= MAX_FILE as usize && !s.contains('\0'),
        "Binary or oversized file"
    );
    Ok((s, meta))
}

fn digest(s: &str) -> String {
    format!("{:x}", Sha256::digest(s.as_bytes()))
}
fn handle_path(f: &File) -> PathBuf {
    PathBuf::from(format!("/proc/self/fd/{}", f.as_raw_fd()))
}

fn replace(root: &File, path: &Path, expected: &str, text: &str) -> Result<Value> {
    ensure!(
        relative(path) && text.len() <= MAX_FILE as usize && !text.contains('\0'),
        "Invalid path or content"
    );
    let parent = match path.parent().filter(|p| !p.as_os_str().is_empty()) {
        None => root.try_clone()?,
        Some(p) => open_in(root, p, true)?,
    };
    let filename = Path::new(path.file_name().context("Missing name")?);
    let (old, meta) = file_text(&parent, filename)?;
    ensure!(
        meta.uid() == unsafe { libc::geteuid() } && meta.mode() & 0o7200 == 0o200,
        "File is protected or read-only"
    );
    ensure!(
        digest(&old) == expected,
        "File changed since preview. Review a new diff."
    );
    let dir = handle_path(&parent);
    let mut tmp = NamedTempFile::new_in(&dir)?;
    tmp.write_all(text.as_bytes())?;
    tmp.as_file()
        .set_permissions(fs::Permissions::from_mode(meta.mode() & 0o777))?;
    tmp.as_file().sync_all()?;
    let (latest, check) = file_text(&parent, filename)?;
    ensure!(
        check.ino() == meta.ino() && check.mode() == meta.mode() && latest == old,
        "File changed during save"
    );
    tmp.persist(dir.join(filename))?;
    parent.sync_all()?;
    let (saved, _) = file_text(root, path)?;
    ensure!(
        saved == text,
        "Save verification failed. Inspect the file before retrying."
    );
    Ok(json!({"hash":digest(&saved)}))
}

fn inventory(root: &File) -> Result<Vec<PathBuf>> {
    let mut files = Vec::new();
    let mut pending = vec![PathBuf::new()];
    let mut seen = 0;
    while let Some(base) = pending.pop() {
        let dir = if base.as_os_str().is_empty() {
            root.try_clone()?
        } else {
            open_in(root, &base, true)?
        };
        for entry in fs::read_dir(handle_path(&dir))? {
            seen += 1;
            ensure!(
                seen <= MAX_ITEMS,
                "Select a smaller project (4,000 entries maximum)"
            );
            let entry = entry?;
            let path = base.join(entry.file_name());
            if !relative(&path) {
                continue;
            }
            let ty = entry.file_type()?;
            if ty.is_dir() && path.components().count() < 16 {
                pending.push(path);
            } else if ty.is_file() {
                files.push(path);
            }
        }
    }
    files.sort();
    Ok(files)
}

fn run(root: &File, req: Request) -> Result<Value> {
    match req {
        Request::Read { path } => {
            let (text, _) = file_text(root, &path)?;
            Ok(json!({"text":text,"hash":digest(&text)}))
        }
        Request::Replace {
            path,
            expected,
            text,
        } => replace(root, &path, &expected, &text),
        Request::List => Ok(json!({"paths":inventory(root)?})),
        Request::Find { query } => {
            ensure!(
                !query.trim().is_empty() && query.len() <= 200,
                "Use a search term of 1 to 200 bytes"
            );
            let query = query.to_lowercase();
            let mut hits = Vec::new();
            let mut bytes = 0;
            for file in inventory(root)? {
                let Ok((text, _)) = file_text(root, &file) else {
                    continue;
                };
                bytes += text.len();
                ensure!(
                    bytes <= MAX_PROJECT,
                    "Search exceeds 32 MiB. Select a smaller project."
                );
                for (i, line) in text.lines().enumerate() {
                    if line.to_lowercase().contains(&query) {
                        hits.push(json!({"path":file,"line":i+1,"preview":line.chars().take(180).collect::<String>()}));
                        if hits.len() == 100 {
                            return Ok(json!({"hits":hits,"limited":true}));
                        }
                    }
                }
            }
            Ok(json!({"hits":hits,"limited":false}))
        }
        Request::Snapshot => {
            let mut files = serde_json::Map::new();
            let mut bytes = 0;
            for path in inventory(root)? {
                let Ok((text, _)) = file_text(root, &path) else {
                    continue;
                };
                bytes += text.len();
                ensure!(bytes <= MAX_PROJECT, "Snapshot exceeds 32 MiB");
                files.insert(
                    path.to_str().context("Invalid path")?.into(),
                    Value::String(text),
                );
            }
            Ok(Value::Object(files))
        }
    }
}

fn main() -> Result<()> {
    let root = fs::canonicalize(env::args_os().nth(1).context("Pass a project directory")?)?;
    if !root.is_dir() || root.parent().is_none() {
        bail!("Pick a project directory");
    }
    let dir = File::open(root)?;
    let req = serde_json::from_reader(io::stdin().lock().take(4 * 1024 * 1024))?;
    serde_json::to_writer(io::stdout().lock(), &run(&dir, req)?)?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn paths() {
        for bad in [
            "/tmp/a",
            "../x",
            "a/../b",
            "a/.env",
            "a/.git/config",
            "id_rsa",
            "a.key",
            "credentials.json",
            "dir/node_modules/x",
        ] {
            assert!(!relative(Path::new(bad)));
        }
        assert!(relative(Path::new("src/main.rs")));
    }
    #[test]
    fn no_links_and_no_stale_write() -> Result<()> {
        let t = tempfile::tempdir()?;
        let base = t.path();
        let d = File::open(base)?;
        fs::write(base.join("a"), "first")?;
        std::os::unix::fs::symlink("a", base.join("b"))?;
        assert!(file_text(&d, Path::new("b")).is_err());
        let path = Path::new("a");
        replace(&d, path, &digest("first"), "second")?;
        assert!(replace(&d, path, &digest("first"), "third").is_err());
        assert_eq!(file_text(&d, path)?.0, "second");
        fs::hard_link(base.join("a"), base.join("c"))?;
        assert!(file_text(&d, path).is_err());
        Ok(())
    }
}
