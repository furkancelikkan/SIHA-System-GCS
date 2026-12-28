# AQUILA: Ground Control Station for Fighter UAV Missions

![CI](https://img.shields.io/github/actions/workflow/status/furkancelikkan/SIHA-System-GCS/main.yml?branch=main&label=CI)
![Python](https://img.shields.io/badge/python-3.11%20%7C%203.12-blue)
![License](https://img.shields.io/badge/license-MIT-green)

AQUILA is a ground control station (GCS) written for the TEKNOFEST 2026 Fighter UAV (Savaşan İHA) competition. It detects a rival aircraft in the onboard video, steers the gimbal to keep it centred, decides when a valid lock has been held, and reports the lock, telemetry, kamikaze and QR events to the competition server in the format of the official 2026 communication document. A separate planner routes the aircraft around the server's no-fly zones (HSS).

![AQUILA GCS main window at 1920x1080](docs/images/gcs_live_video.png)

<sub>Main window at 1920×1080. The video is a recorded aerial flight streamed with `tools/play_video_udp.py`, and the telemetry values are test input. Video frame: "BERLIN VIA DRONE" by STUDIO K, [CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/), via [Wikimedia Commons](https://commons.wikimedia.org/wiki/File:BERLIN_VIA_DRONE_by_STUDIO_K.webm). This screenshot is shared under the same licence.</sub>

**Status.** Tested in a Unity software-in-the-loop (SITL) environment and against a mock competition server that enforces the document's rules. End-to-end locking on a real aircraft and the real server has not been validated.

## System overview

```
Unity SITL / onboard camera ──UDP 5000, JPEG──▶ VideoWorker ──▶ YOLO11 detection
                                                                   │
                                                     target box, centre error (ex, ey)
                                                                   │
                                      LockOnFsm: SEARCH → LOCKING → LOCKED / LOST
                                         │                         │
              gimbal yaw/pitch ◀──UDP 14551, JSON── P controller   └─▶ /api/kilitlenme_bilgisi
Unity telemetry ──UDP 14552──▶ TelemetryWorker ──▶ OSD, map, radar ──▶ /api/telemetri_gonder (1–2 Hz)
Autopilot (ArduPilot SITL) ◀──MAVLink 14550 / 14553──▶ flight modes, take-off, RTL, guided waypoints
Competition server ──▶ rival positions, server clock, QR coordinate, HSS zones ──▶ corridor planner
```

## Main features

| Area | What it does | Where |
|---|---|---|
| Target detection | YOLO11 on each N-th frame, best box of the configured class (default COCO `airplane`) | `target_tracking.py` |
| Lock-on logic | A lock counts after the target stays inside the centre tolerance for 4.0 s and covers at least 5 % of the frame; losses shorter than 200 ms are tolerated | `main_logic.py` |
| Gimbal control | Proportional yaw/pitch command from the normalised centre error, clamped and de-duplicated | `control_mapper.py`, `actuator_interface.py` |
| Competition client | Login, server-clock sync with RTT correction, 1–2 Hz telemetry, rival list, lock, kamikaze, QR and HSS endpoints, automatic re-login | `CompetitionManager.py`, `competition_protocol.py` |
| No-fly-zone routing | Zones are inflated by a 20 % safety margin; nodes on the zone circles, gates at circle intersections, a k-nearest-neighbour graph and Dijkstra give the shortest safe corridor | `hss_corridor_pathfinding.py` |
| Operator interface | PySide6 window with live video and OSD, offline Leaflet map, radar view, rival UAV table, QR reader, flight-mode and mission buttons | `gui_main.py`, `gcs/` |
| Simulation | Unity 6 scene with a manoeuvring target, camera streamer, gimbal receiver and telemetry sender | `Savasan_IHA_SITL/` |

## Engineering practice

- **Pure logic separated from the GUI.** Lock-on, tracking, geometry, protocol and routing modules import no Qt code and are unit tested on their own.
- **One code path.** The headless debug loop (`main.py`) and the GUI use the same detector, state machine and controller.
- **Tests and CI.** 57 pytest cases cover the protocol packets, the competition client against the mock server, the lock-on state machine, the corridor planner and the geometry helpers. GitHub Actions runs Ruff, Ruff format, Mypy and pytest on Python 3.11 and 3.12 for every push and pull request.
- **Hardware-free development.** `tools/mock_competition_server.py` enforces the document's rules (401 without a session, 400 above 2 Hz or for out-of-range fields) and returns two circling rival UAVs. A dry-run switch keeps actuator commands in the log only.
- **Configuration.** Ports, thresholds, model path and credentials come from `config.py` and environment variables. Credentials are never stored in the code.

## Getting started

```bash
pip install -r requirements.txt
pytest                                         # all tests, no hardware needed
python tools/mock_competition_server.py --port 5000 --hss
```

In a second terminal (PowerShell):

```powershell
$env:AQUILA_API_BASE_URL="http://127.0.0.1:5000"; $env:AQUILA_API_USER="aquila"; $env:AQUILA_API_PASS="aquila"
python gui_main.py
```

Before opening the Unity project, import the free **Simple Aircraft Pack** by Polyeler from the Unity Asset Store; the target aircraft prefab comes from it and is not redistributed here. Then press Play in the Unity scene `Savasan_IHA_SITL/Assets/unity son.unity` (Unity 6000.4.3f1) to stream video and telemetry. `python main.py` runs the same tracking loop without the GUI, and `python lockon_simulator.py` tests the lock rule with the mouse.

To check the video view without Unity, stream any recorded flight video (MP4, WebM, AVI) to the GCS the same way the simulator does, one JPEG frame per UDP datagram:

```bash
python tools/play_video_udp.py flight.mp4 --loop
```

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `AQUILA_API_BASE_URL` | `http://127.0.0.25:5000` | Competition server address |
| `AQUILA_API_USER`, `AQUILA_API_PASS` | none | Team credentials |
| `AQUILA_VIDEO_UDP_PORT` | `5000` | Incoming JPEG video |
| `AQUILA_CONTROL_UDP_PORT` | `14551` | Outgoing gimbal commands |
| `AQUILA_TELEMETRY_UDP_PORT` | `14552` | Incoming Unity telemetry |
| `AQUILA_YOLO_MODEL` | `yolo11n.pt` | Detection model, downloaded on first run |
| `AQUILA_TARGET_CLASS_ID` / `_LABEL` | `4` / `airplane` | Target class; empty disables the filter |
| `AQUILA_YOLO_CONF` | `0.5` | Minimum detection confidence |
| `AQUILA_LOCK_REQUIRED_SEC` | `4.0` | Time the target must stay centred |
| `AQUILA_LOCK_CENTER_TOL` | `0.15` | Centre tolerance, normalised to [-1, 1] |
| `AQUILA_TRACK_KP` | `80` | Gimbal proportional gain |
| `AQUILA_ACTUATOR_DRY_RUN` | `0` | `1` logs gimbal commands without sending them |
| `AQUILA_MAVLINK_SIM` | `0` | `1` makes `main.py` generate random telemetry |

## Repository layout

| Path | Contents |
|---|---|
| `gui_main.py`, `gcs/` | Operator interface and its workers, OSD, styles, map and radar widgets |
| `target_tracking.py`, `main_logic.py`, `control_mapper.py` | Detection, lock-on state machine, controller |
| `CompetitionManager.py`, `competition_protocol.py` | Competition server client and packet builders |
| `hss_corridor_pathfinding.py`, `geo_utils.py` | No-fly-zone routing and geometry |
| `mavlink_listener.py`, `mavlink_payloads.py` | Autopilot link |
| `Savasan_IHA_SITL/` | Unity simulation |
| `tests/`, `tools/` | Unit tests, mock server, text extractor for the competition document (place the PDF in `docs/` locally) |
| `docs/images/` | Screenshots |

## Known limitations

- The detector is the stock YOLO11n `airplane` class. A model trained on fixed-wing UAV images is needed for the competition.
- The gimbal controller is proportional only, so fast-turning targets cause lag and overshoot.

## Screenshots

| No video signal | Log tab |
|---|---|
| ![No video](docs/images/gcs_no_video.png) | ![Log tab](docs/images/gcs_log_tab.png) |

When frames stop, the video view shows a plain "No video" screen and hides the OSD. The Log tab shows the event log, the telemetry uplink to the competition server and the QR detections side by side.

## License

MIT, see [LICENSE](LICENSE).
