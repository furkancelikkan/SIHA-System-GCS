using UnityEngine;

/// <summary>
/// Testte ilk anda yercekimini kapatir; kontrol girdisi (yaw/pitch) gelince gravity'yi acar.
/// </summary>
[DisallowMultipleComponent]
public class AquilaGravityArmOnControl : MonoBehaviour
{
    public UnityUdpControlReceiver controlReceiver;
    public Rigidbody targetRigidbody;
    public float commandThreshold = 0.5f;
    public float requireStableCommandSec = 0.15f;

    private float _activeCommandAccum;
    private bool _armedGravity;

    void Awake()
    {
        if (targetRigidbody == null)
            targetRigidbody = GetComponent<Rigidbody>();
        if (controlReceiver == null)
            controlReceiver = GetComponent<UnityUdpControlReceiver>();

        if (targetRigidbody != null)
            targetRigidbody.useGravity = false;
    }

    void Update()
    {
        if (_armedGravity || targetRigidbody == null || controlReceiver == null)
            return;

        bool active = controlReceiver.HasRecentPacket(0.5f)
            && controlReceiver.LatestCommandMagnitudeAbs >= commandThreshold;
        if (active)
        {
            _activeCommandAccum += Time.deltaTime;
            if (_activeCommandAccum >= requireStableCommandSec)
            {
                targetRigidbody.useGravity = true;
                _armedGravity = true;
            }
        }
        else
        {
            _activeCommandAccum = 0f;
        }
    }
}
