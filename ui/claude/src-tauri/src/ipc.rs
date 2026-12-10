use anyhow::{anyhow, Context, Result};
use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::io::{BufRead, BufReader, Write};
use std::net::{TcpStream, ToSocketAddrs};
use std::time::Duration;
use tokio::sync::Mutex;
use tracing::{debug, error, info, warn};

const PORT_RANGE: std::ops::RangeInclusive<u16> = 47800..=47820;
const CONNECT_TIMEOUT: Duration = Duration::from_secs(3);
const MAGIC: &str = "ARIS-IPC";
const PROTO_VERSION: u32 = 1;

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Handshake {
    pub magic: String,
    pub proto: u32,
    pub role: String,
    pub pid: u32,
    pub app: String,
    pub version: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(untagged)]
pub enum Message {
    Request {
        id: u64,
        cmd: String,
        args: Value,
    },
    Response {
        id: u64,
        ok: bool,
        #[serde(skip_serializing_if = "Option::is_none")]
        data: Option<Value>,
        #[serde(skip_serializing_if = "Option::is_none")]
        error: Option<ErrorInfo>,
    },
    Event {
        event: String,
        data: Value,
    },
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ErrorInfo {
    pub code: String,
    pub message: String,
}

pub struct IpcClient {
    stream: Option<TcpStream>,
    next_id: u64,
}

impl IpcClient {
    pub fn new() -> Self {
        Self {
            stream: None,
            next_id: 1,
        }
    }

    /// 发现并连接到后端
    pub fn connect(&mut self) -> Result<()> {
        // 1. 尝试读取端口文件
        let candidates = self.read_port_files();

        // 2. 加入端口段扫描
        let all_ports: Vec<u16> = candidates
            .into_iter()
            .chain(PORT_RANGE)
            .collect();

        // 3. 逐个尝试连接
        for port in all_ports {
            match self.try_connect(port) {
                Ok(()) => {
                    info!("Connected to Aris2 backend at port {}", port);
                    return Ok(());
                }
                Err(e) => {
                    debug!("Port {} failed: {}", port, e);
                    continue;
                }
            }
        }

        Err(anyhow!("Failed to connect to Aris2 backend: no responding port found"))
    }

    fn read_port_files(&self) -> Vec<u16> {
        let mut ports = Vec::new();

        // %LOCALAPPDATA%\Aris\ipc.port
        if let Ok(local_app_data) = std::env::var("LOCALAPPDATA") {
            let path = format!("{}\\Aris\\ipc.port", local_app_data);
            if let Ok(content) = std::fs::read_to_string(&path) {
                if let Ok(port) = content.trim().parse::<u16>() {
                    if (1..=65535).contains(&port) {
                        ports.push(port);
                    }
                }
            }
        }

        // %ProgramData%\Aris\ipc.port
        if let Ok(program_data) = std::env::var("ProgramData") {
            let path = format!("{}\\Aris\\ipc.port", program_data);
            if let Ok(content) = std::fs::read_to_string(&path) {
                if let Ok(port) = content.trim().parse::<u16>() {
                    if (1..=65535).contains(&port) && !ports.contains(&port) {
                        ports.push(port);
                    }
                }
            }
        }

        ports
    }

    fn try_connect(&mut self, port: u16) -> Result<()> {
        let addr = format!("127.0.0.1:{}", port);
        let mut stream = TcpStream::connect_timeout(
            &addr.to_socket_addrs()?.next().context("Invalid address")?,
            CONNECT_TIMEOUT,
        )?;

        stream.set_read_timeout(Some(Duration::from_secs(5)))?;
        stream.set_write_timeout(Some(Duration::from_secs(5)))?;

        // 发送握手
        let handshake = Handshake {
            magic: MAGIC.to_string(),
            proto: PROTO_VERSION,
            role: "client".to_string(),
            pid: std::process::id(),
            app: "Aris".to_string(),
            version: "2.0.0".to_string(),
        };

        self.write_frame(&mut stream, &handshake)?;

        // 接收握手响应
        let response: Handshake = self.read_frame(&mut stream)?;

        if response.magic != MAGIC {
            return Err(anyhow!("Invalid magic: {}", response.magic));
        }

        if response.role != "backend" {
            return Err(anyhow!("Unexpected role: {}", response.role));
        }

        if response.proto != PROTO_VERSION {
            return Err(anyhow!("Protocol version mismatch: {}", response.proto));
        }

        self.stream = Some(stream);
        Ok(())
    }

    fn write_frame<T: Serialize>(&self, stream: &mut TcpStream, msg: &T) -> Result<()> {
        let json = serde_json::to_string(msg)?;
        let bytes = json.as_bytes();
        let len = bytes.len() as u32;

        stream.write_all(&len.to_be_bytes())?;
        stream.write_all(bytes)?;
        stream.flush()?;

        Ok(())
    }

    fn read_frame<T: for<'de> Deserialize<'de>>(&self, stream: &mut TcpStream) -> Result<T> {
        let mut len_bytes = [0u8; 4];
        std::io::Read::read_exact(stream, &mut len_bytes)?;
        let len = u32::from_be_bytes(len_bytes) as usize;

        if len > 8 * 1024 * 1024 {
            return Err(anyhow!("Frame too large: {} bytes", len));
        }

        let mut buffer = vec![0u8; len];
        std::io::Read::read_exact(stream, &mut buffer)?;

        let msg = serde_json::from_slice(&buffer)?;
        Ok(msg)
    }

    pub fn send_command(&mut self, cmd: &str, args: Value) -> Result<Value> {
        let stream = self.stream.as_mut().context("Not connected")?;

        let id = self.next_id;
        self.next_id += 1;

        let request = Message::Request {
            id,
            cmd: cmd.to_string(),
            args,
        };

        self.write_frame(stream, &request)?;

        // 读取响应（跳过事件帧）
        loop {
            let msg: Message = self.read_frame(stream)?;
            match msg {
                Message::Response { id: resp_id, ok, data, error } if resp_id == id => {
                    if ok {
                        return Ok(data.unwrap_or(Value::Null));
                    } else {
                        let err = error.unwrap_or(ErrorInfo {
                            code: "unknown".to_string(),
                            message: "Unknown error".to_string(),
                        });
                        return Err(anyhow!("[{}] {}", err.code, err.message));
                    }
                }
                Message::Event { .. } => {
                    // 跳过事件帧
                    continue;
                }
                _ => {
                    return Err(anyhow!("Unexpected message type"));
                }
            }
        }
    }

    pub fn disconnect(&mut self) {
        self.stream = None;
    }
}
