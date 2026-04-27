using System;
using System.Net;
using System.Net.Sockets;
using System.Text;
using UnityEngine;

[Serializable]
public class AquilaTelemetryUdpPayload
{
    // Legacy alanlar (GUI uyumu için)
    public float alt;
    public float speed;
    public float roll;
    public float pitch;
    public float yaw;

    // TEKNOFEST 2026 telemetri alanları
    public int takim_numarasi;
    public float iha_enlem;
    public float iha_boylam;
    public float iha_irtifa;
    public float iha_dikilme;
    public float iha_yonelme;
    public float iha_yatis;
    public float iha_hiz;
    public float iha_batarya;
    public int iha_otonom;
    public int iha_kilitlenme;
    public int hedef_merkez_X;
    public int hedef_merkez_Y;
    public int hedef_genislik;
    public int hedef_yukseklik;
    public AquilaServerTime gps_saati;
}

[Serializable]
public class AquilaServerTime
{
    public int gun;
    public int saat;
    public int dakika;
    public int saniye;
    public int milisaniye;
}

/// <summary>
/// Rigidbody hızı (km/h), irtifa (Y) ve Euler açılarını JSON ile 127.0.0.1:14552'ye UDP gönderir.
/// </summary>
[DisallowMultipleComponent]
public class UnityTelemetrySender : MonoBehaviour
{
    public string remoteHost = "127.0.0.1";
    public int remotePort = 14552;
    public int takimNumarasi = 1;
    [Range(0, 1)] public int ihaOtonom = 1;

    [Header("Geo Mapping (Unity world -> lat/lon)")]
    [Tooltip("Unity (0,0,0) noktasının coğrafi karşılığı.")]
    public double originLatitude = 41.508775;
    public double originLongitude = 36.118335;
    [Tooltip("1 Unity metre = kaç metre kabul edilecek.")]
    public double worldMetersScale = 1.0;

    [Range(1, 60)]
    public int sendRateHz = 20;

    private const float MpsToKmh = 3.6f;

    private UdpClient _udp;
    private IPEndPoint _remoteEndPoint;
    private Rigidbody _body;
    private float _accum;
    private float _interval;

    private static double Deg2Rad(double v) => v * (Math.PI / 180.0);

    private void WorldToLatLon(Vector3 pos, out double lat, out double lon)
    {
        // X -> doğu-batı, Z -> kuzey-güney varsayımı
        double metersNorth = pos.z * worldMetersScale;
        double metersEast = pos.x * worldMetersScale;

        double dLat = metersNorth / 111320.0;
        double latRad = Deg2Rad(originLatitude);
        double metersPerDegLon = Math.Max(1e-6, 111320.0 * Math.Cos(latRad));
        double dLon = metersEast / metersPerDegLon;

        lat = originLatitude + dLat;
        lon = originLongitude + dLon;
    }

    void Awake()
    {
        _body = GetComponent<Rigidbody>();
    }

    void Start()
    {
        _interval = sendRateHz > 0 ? 1f / sendRateHz : 0.05f;
        try
        {
            _udp = new UdpClient();
            _remoteEndPoint = new IPEndPoint(IPAddress.Parse(remoteHost), remotePort);
        }
        catch (Exception ex)
        {
            Debug.LogError($"UnityTelemetrySender UDP init failed: {ex.Message}");
            enabled = false;
        }
    }

    void FixedUpdate()
    {
        if (_udp == null || _remoteEndPoint == null)
            return;

        _accum += Time.fixedDeltaTime;
        if (_accum < _interval)
            return;

        _accum = 0f;

        Vector3 v = _body != null ? _body.linearVelocity : Vector3.zero;
        float speedKmh = v.magnitude * MpsToKmh;
        WorldToLatLon(transform.position, out double lat, out double lon);

        Vector3 euler = transform.eulerAngles;
        DateTime utcNow = DateTime.UtcNow;
        var payload = new AquilaTelemetryUdpPayload
        {
            // Legacy
            alt = transform.position.y,
            speed = speedKmh,
            roll = euler.z,
            pitch = euler.x,
            yaw = euler.y,

            // TEKNOFEST 2026 format
            takim_numarasi = takimNumarasi,
            iha_enlem = (float)lat,
            iha_boylam = (float)lon,
            iha_irtifa = transform.position.y,
            iha_dikilme = euler.x,
            iha_yonelme = euler.y,
            iha_yatis = euler.z,
            iha_hiz = v.magnitude,
            iha_batarya = 100f,
            iha_otonom = ihaOtonom,
            iha_kilitlenme = 0,
            hedef_merkez_X = 0,
            hedef_merkez_Y = 0,
            hedef_genislik = 0,
            hedef_yukseklik = 0,
            gps_saati = new AquilaServerTime
            {
                gun = utcNow.Day,
                saat = utcNow.Hour,
                dakika = utcNow.Minute,
                saniye = utcNow.Second,
                milisaniye = utcNow.Millisecond
            }
        };

        byte[] bytes = Encoding.UTF8.GetBytes(JsonUtility.ToJson(payload));

        try
        {
            _udp.Send(bytes, bytes.Length, _remoteEndPoint);
        }
        catch (Exception ex)
        {
            Debug.LogWarning($"UnityTelemetrySender send failed: {ex.Message}");
        }
    }

    void OnDestroy()
    {
        if (_udp == null)
            return;

        try
        {
            _udp.Close();
        }
        catch (Exception)
        {
            // ignore
        }

        _udp = null;
    }
}
