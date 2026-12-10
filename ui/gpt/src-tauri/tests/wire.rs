#[path = "../src/ipc.rs"]
mod ipc;

use serde_json::{json, Value};
use std::{
    env, fs,
    io::{Read, Write},
    net::{Ipv4Addr, TcpListener, TcpStream},
    thread,
    time::Duration,
};

fn read(stream: &mut TcpStream) -> Value {
    let mut head = [0; 4];
    stream.read_exact(&mut head).unwrap();
    let mut data = vec![0; u32::from_be_bytes(head) as usize];
    stream.read_exact(&mut data).unwrap();
    serde_json::from_slice(&data).unwrap()
}
fn write(stream: &mut TcpStream, v: Value) {
    let data = serde_json::to_vec(&v).unwrap();
    stream
        .write_all(&(data.len() as u32).to_be_bytes())
        .unwrap();
    stream.write_all(&data).unwrap();
}

#[test]
fn discovers_local_backend_and_dispatches_events_and_errors() {
    let server = TcpListener::bind((Ipv4Addr::LOCALHOST, 0)).unwrap();
    let port = server.local_addr().unwrap().port();
    let dir = std::path::PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .join("../dist/wire-test")
        .join(std::process::id().to_string());
    fs::create_dir_all(dir.join(".temp")).unwrap();
    fs::write(dir.join(".temp/ipc.port"), port.to_string()).unwrap();
    env::set_var("ARIS_DATA_DIR", &dir);
    let worker = thread::spawn(move || {
        let (mut stream, _) = server.accept().unwrap();
        stream
            .set_read_timeout(Some(Duration::from_secs(3)))
            .unwrap();
        let hello = read(&mut stream);
        assert_eq!(hello["magic"], "ARIS-IPC");
        assert_eq!(hello["role"], "client");
        assert_eq!(hello["pid"], std::process::id());
        write(
            &mut stream,
            json!({"magic":"ARIS-IPC","role":"backend","proto":1}),
        );
        let call = read(&mut stream);
        assert_eq!(call["cmd"], "subscribe");
        write(
            &mut stream,
            json!({"event":"status","data":{"state":"自定义状态"}}),
        );
        write(
            &mut stream,
            json!({"id":call["id"],"ok":true,"data":{"subscribed":["status"]}}),
        );
        let call = read(&mut stream);
        assert_eq!(call["cmd"], "update_chain");
        write(
            &mut stream,
            json!({"id":call["id"],"ok":false,"error":{"code":"write_disabled","message":"只读"}}),
        );
        stream
            .write_all(&((8 * 1024 * 1024 + 1) as u32).to_be_bytes())
            .unwrap();
    });
    let mut wire = ipc::discover().unwrap();
    wire.timeout(Some(Duration::from_secs(3))).unwrap();
    let mut events = Vec::new();
    assert_eq!(
        wire.call("subscribe", json!({"events":["status"]}), |e| events
            .push(e))
            .unwrap()["subscribed"],
        json!(["status"])
    );
    assert_eq!(events[0]["data"]["state"], "自定义状态");
    let error = wire.call("update_chain", json!({}), |_| {}).unwrap_err();
    assert_eq!(
        serde_json::to_value(error).unwrap(),
        json!({"code":"write_disabled","message":"只读"})
    );
    let error = wire.read().unwrap_err();
    assert_eq!(serde_json::to_value(error).unwrap()["code"], "protocol");
    worker.join().unwrap();
    env::remove_var("ARIS_DATA_DIR");
    fs::remove_file(dir.join(".temp/ipc.port")).unwrap();
    fs::remove_dir(dir.join(".temp")).unwrap();
    fs::remove_dir(dir).unwrap();
}
