using System;
using System.Net;
using System.Net.Sockets;
using System.Text;
using UnityEngine;

[Serializable]
public class ControlPacket
{
    public float yaw;
    public float pitch;
}

/// <summary>
/// 127.0.0.1:14551 üzerinde JSON {"yaw":float,"pitch":float} dinler.
/// Gelen değerleri Mathf.SmoothDampAngle ile X (pitch) ve Y (yaw) Euler eksenlerine uygular.
/// </summary>
[DisallowMultipleComponent]
public class UnityUdpControlReceiver : MonoBehaviour
{
    [Header("UDP")]
    public string listenIp = "127.0.0.1";
    public int listenPort = 14551;

    [Header("Target")]
    public Transform targetObject;
    public bool useLocalRotation = true;

    [Header("Smoothing")]
    public float angleSmoothTime = 0.12f;
    [Tooltip("0 = sınırsız derece/saniye.")]
    public float maxAngleSpeedDegPerSec = 0f;

    private UdpClient _udpClient;
    private IPEndPoint _remoteSender;

    private readonly object _packetLock = new object();
    private float _latestYaw;
    private float _latestPitch;
    private bool _hasPacket;

    private float _smoothedYaw;
    private float _smoothedPitch;
    private float _yawVel;
    private float _pitchVel;
    private float _latestPacketTime;

    public float LatestCommandMagnitudeAbs
    {
        get
        {
            lock (_packetLock)
            {
                return Mathf.Max(Mathf.Abs(_latestYaw), Mathf.Abs(_latestPitch));
            }
        }
    }

    public float LatestYawCommand
    {
        get
        {
            lock (_packetLock) { return _latestYaw; }
        }
    }

    public float LatestPitchCommand
    {
        get
        {
            lock (_packetLock) { return _latestPitch; }
        }
    }

    public bool HasRecentPacket(float maxAgeSec = 0.5f)
    {
        return (Time.realtimeSinceStartup - _latestPacketTime) <= maxAgeSec;
    }

    void Awake()
    {
        if (targetObject == null)
            targetObject = transform;
    }

    void Start()
    {
        if (targetObject == null)
            targetObject = transform;

        Vector3 e = (useLocalRotation ? targetObject.localRotation : targetObject.rotation).eulerAngles;
        _smoothedPitch = e.x;
        _smoothedYaw = e.y;

        StartListening();
    }

    void OnDestroy()
    {
        StopListening();
    }

    void OnDisable()
    {
        StopListening();
    }

    private void StartListening()
    {
        StopListening();

        try
        {
            var bindEndPoint = new IPEndPoint(IPAddress.Parse(listenIp), listenPort);
            _udpClient = new UdpClient();
            _udpClient.Client.SetSocketOption(SocketOptionLevel.Socket, SocketOptionName.ReuseAddress, true);
            _udpClient.Client.Bind(bindEndPoint);
            _remoteSender = new IPEndPoint(IPAddress.Any, 0);
            _udpClient.BeginReceive(OnReceive, null);
            Debug.Log($"UnityUdpControlReceiver listening on {listenIp}:{listenPort}");
        }
        catch (Exception ex)
        {
            Debug.LogError($"UnityUdpControlReceiver bind failed ({listenIp}:{listenPort}): {ex.Message}");
            _udpClient = null;
        }
    }

    private void StopListening()
    {
        if (_udpClient == null)
            return;

        try
        {
            _udpClient.Close();
        }
        catch (Exception)
        {
            // ignore
        }

        _udpClient = null;
    }

    private void OnReceive(IAsyncResult ar)
    {
        if (_udpClient == null)
            return;

        try
        {
            byte[] data = _udpClient.EndReceive(ar, ref _remoteSender);
            string json = Encoding.UTF8.GetString(data);
            ControlPacket packet = JsonUtility.FromJson<ControlPacket>(json);
            if (packet != null)
            {
                lock (_packetLock)
                {
                    _latestYaw = packet.yaw;
                    _latestPitch = packet.pitch;
                    _hasPacket = true;
                    _latestPacketTime = Time.realtimeSinceStartup;
                }
            }
        }
        catch (ObjectDisposedException)
        {
            return;
        }
        catch (Exception ex)
        {
            Debug.LogWarning($"UnityUdpControlReceiver parse error: {ex.Message}");
        }
        finally
        {
            if (_udpClient != null)
            {
                try
                {
                    _udpClient.BeginReceive(OnReceive, null);
                }
                catch (ObjectDisposedException) { }
                catch (Exception ex)
                {
                    Debug.LogWarning($"UnityUdpControlReceiver BeginReceive: {ex.Message}");
                }
            }
        }
    }

    void Update()
    {
        if (targetObject == null)
            return;

        float targetYaw;
        float targetPitch;
        lock (_packetLock)
        {
            if (!_hasPacket)
            {
                targetYaw = _smoothedYaw;
                targetPitch = _smoothedPitch;
            }
            else
            {
                targetYaw = _latestYaw;
                targetPitch = _latestPitch;
            }
        }

        float maxSpeed = maxAngleSpeedDegPerSec > 0f ? maxAngleSpeedDegPerSec : Mathf.Infinity;

        _smoothedYaw = Mathf.SmoothDampAngle(
            _smoothedYaw,
            targetYaw,
            ref _yawVel,
            angleSmoothTime,
            maxSpeed,
            Time.deltaTime);

        _smoothedPitch = Mathf.SmoothDampAngle(
            _smoothedPitch,
            targetPitch,
            ref _pitchVel,
            angleSmoothTime,
            maxSpeed,
            Time.deltaTime);

        // X = pitch, Y = yaw, Z roll korunmuyor (0) — dış kaynaklı tam yönelim için roll ayrı tutulabilir
        Quaternion smoothed = Quaternion.Euler(_smoothedPitch, _smoothedYaw, 0f);

        if (useLocalRotation)
            targetObject.localRotation = smoothed;
        else
            targetObject.rotation = smoothed;
    }
}
