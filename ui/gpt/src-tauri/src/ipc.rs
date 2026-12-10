use serde::Serialize;
use serde_json::{json, Value};
use std::{
    env, fs,
    io::{self, Read, Write},
    net::{Ipv4Addr, SocketAddr, TcpStream},
    path::PathBuf,
    time::{Duration, Instant},
};

const MAX_FRAME: usize = 8 * 1024 * 1024;
const PROTO: u64 = 1;

#[derive(Debug, Serialize)]
pub struct WireError {
    code: String,
    pub message: String,
}
impl WireError {
    pub fn new(code: &str, message: impl Into<String>) -> Self {
        Self {
            code: code.into(),
            message: message.into(),
        }
    }
}
impl From<io::Error> for WireError {
    fn from(error: io::Error) -> Self {
        Self::new("offline", format!("本地通信中断：{error}"))
    }
}

pub struct Wire(TcpStream);
impl Wire {
    pub fn timeout(&self, duration: Option<Duration>) -> Result<(), WireError> {
        self.0.set_read_timeout(duration)?;
        self.0.set_write_timeout(duration)?;
        Ok(())
    }

    fn write(&mut self, value: &Value) -> Result<(), WireError> {
        let data =
            serde_json::to_vec(value).map_err(|_| WireError::new("bad_args", "无法编码请求。"))?;
        if data.is_empty() || data.len() > MAX_FRAME {
            return Err(WireError::new("bad_args", "请求超过 8 MB。"));
        }
        self.0.write_all(&(data.len() as u32).to_be_bytes())?;
        self.0.write_all(&data)?;
        Ok(())
    }
    fn read_full(
        &mut self,
        mut target: &mut [u8],
        deadline: Option<Instant>,
    ) -> Result<(), WireError> {
        while !target.is_empty() {
            if let Some(end) = deadline {
                let remaining = end.saturating_duration_since(Instant::now());
                if remaining.is_zero() {
                    return Err(WireError::new("offline", "本地接口响应超时。"));
                }
                self.0
                    .set_read_timeout(Some(remaining.max(Duration::from_millis(1))))?;
            }
            let count = match self.0.read(target) {
                Err(e) if e.kind() == io::ErrorKind::Interrupted => continue,
                result => result?,
            };
            if count == 0 {
                return Err(WireError::new("offline", "后端已断开连接。"));
            }
            target = &mut target[count..];
        }
        Ok(())
    }
    fn read_until(&mut self, deadline: Option<Instant>) -> Result<Value, WireError> {
        let mut head = [0; 4];
        self.read_full(&mut head, deadline)?;
        let len = u32::from_be_bytes(head) as usize;
        if len == 0 || len > MAX_FRAME {
            return Err(WireError::new("protocol", "后端消息长度无效。"));
        }
        let mut buf = vec![0; len];
        self.read_full(&mut buf, deadline)?;
        serde_json::from_slice(&buf)
            .map_err(|_| WireError::new("protocol", "后端返回了无效 JSON。"))
    }
    pub fn read(&mut self) -> Result<Value, WireError> {
        self.read_until(None)
    }

    pub fn call(
        &mut self,
        name: &str,
        args: Value,
        mut event: impl FnMut(Value),
    ) -> Result<Value, WireError> {
        self.write(&json!({"id":1,"cmd":name,"args":args}))?;
        let deadline = self.0.read_timeout()?.map(|length| Instant::now() + length);
        loop {
            let v = self.read_until(deadline)?;
            if v.get("event").and_then(Value::as_str).is_some() {
                event(v);
                continue;
            }
            if v["id"].as_u64() != Some(1) {
                return Err(WireError::new("protocol", "后端响应编号不匹配。"));
            }
            if v["ok"].as_bool() == Some(true) {
                return Ok(v["data"].clone());
            }
            return Err(WireError::new(
                v["error"]["code"].as_str().unwrap_or("protocol"),
                v["error"]["message"].as_str().unwrap_or("后端响应无效。"),
            ));
        }
    }
}

fn candidates() -> Vec<u16> {
    let mut paths = Vec::new();
    if let Some(data) = env::var_os("ARIS_DATA_DIR") {
        paths.push(PathBuf::from(data).join(".temp/ipc.port"));
    } else if let Ok(exe) = env::current_exe() {
        if let Some(dir) = exe.parent() {
            paths.push(dir.join("data/.temp/ipc.port"));
        }
    }
    for key in ["LOCALAPPDATA", "ProgramData"] {
        if let Some(dir) = env::var_os(key) {
            paths.push(PathBuf::from(dir).join("Aris/ipc.port"));
        }
    }
    let hints = paths.iter().filter_map(|p| {
        let text = fs::read_to_string(p).ok()?;
        text.trim().parse::<u16>().ok().filter(|p| *p != 0)
    });
    let mut ports = Vec::new();
    for port in hints.chain(47800..=47820) {
        if !ports.contains(&port) {
            ports.push(port);
        }
    }
    ports
}

pub fn discover() -> Result<Wire, WireError> {
    let end = Instant::now() + Duration::from_secs(3);
    let mut incompatible = false;
    let ports = candidates();
    for (index, port) in ports.iter().enumerate() {
        let remaining = end.saturating_duration_since(Instant::now());
        if remaining < Duration::from_millis(2) {
            break;
        }
        // Each candidate gets a slice of the remaining budget, not a fresh timeout.
        let slice = (remaining / (ports.len() - index) as u32).min(Duration::from_millis(400));
        let item_end = Instant::now() + slice;
        let address = SocketAddr::from((Ipv4Addr::LOCALHOST, *port));
        let Ok(stream) = TcpStream::connect_timeout(&address, slice) else {
            continue;
        };
        let mut wire = Wire(stream);
        if wire.timeout(Some(slice)).is_err() {
            continue;
        }
        if wire.write(&json!({"magic":"ARIS-IPC","proto":PROTO,"role":"client","pid":std::process::id(),"app":"Aris","version":env!("CARGO_PKG_VERSION")})).is_err() { continue; }
        let Ok(hello) = wire.read_until(Some(item_end)) else {
            continue;
        };
        if hello["magic"] != "ARIS-IPC" || hello["role"] != "backend" {
            continue;
        }
        if hello["proto"]
            .as_u64()
            .filter(|p| *p >= 1 && *p / 1000 == PROTO / 1000)
            .is_none()
        {
            incompatible = true;
            continue;
        }
        return Ok(wire);
    }
    if incompatible {
        Err(WireError::new(
            "protocol",
            "后端协议版本不兼容，请检查两端版本。",
        ))
    } else {
        Err(WireError::new(
            "offline",
            "未找到 Aris 后端，请先单独启动 Aris。",
        ))
    }
}
