using UnityEngine;

/// <summary>
/// Rakip hedef için basit AI:
/// - Lider uçağın yaklaşık 100 m önünde kalır
/// - 80 km/h hızla ilerler
/// - Hafif S manevraları üretir (yaw + lateral salınım)
/// </summary>
[DisallowMultipleComponent]
public class TargetDroneAI : MonoBehaviour
{
    [Header("Leader Tracking")]
    public Transform leader;
    public float forwardOffsetMeters = 100f;
    public float holdAltitudeY = 100f;

    [Header("Speed")]
    [Tooltip("Hedef hız (km/h). Varsayılan 80 km/h.")]
    public float speedKmh = 80f;
    public float positionLerp = 2.5f;

    [Header("S Maneuver")]
    public float yawSAmplitudeDeg = 10f;
    public float yawSFrequencyHz = 0.12f;
    public float lateralAmplitudeMeters = 8f;
    public float lateralFrequencyHz = 0.12f;

    private float _t;

    void Update()
    {
        _t += Time.deltaTime;

        if (leader == null)
        {
            // Lider yoksa kendi yönünde uçuş + hafif S.
            float speedMpsFallback = Mathf.Max(1f, speedKmh / 3.6f);
            transform.position += transform.forward * speedMpsFallback * Time.deltaTime;
            float yawOffsetFallback = Mathf.Sin(_t * Mathf.PI * 2f * yawSFrequencyHz) * yawSAmplitudeDeg;
            transform.rotation = Quaternion.Euler(0f, transform.eulerAngles.y + yawOffsetFallback * Time.deltaTime, 0f);
            return;
        }

        Vector3 leaderForward = leader.forward.sqrMagnitude > 0.001f ? leader.forward.normalized : Vector3.forward;
        Vector3 leaderRight = leader.right.sqrMagnitude > 0.001f ? leader.right.normalized : Vector3.right;

        float lateral = Mathf.Sin(_t * Mathf.PI * 2f * lateralFrequencyHz) * lateralAmplitudeMeters;
        Vector3 desiredPos = leader.position + (leaderForward * forwardOffsetMeters) + (leaderRight * lateral);
        desiredPos.y = holdAltitudeY;

        float speedMps = Mathf.Max(1f, speedKmh / 3.6f);
        Vector3 projected = transform.position + (leaderForward * speedMps * Time.deltaTime);
        projected.y = holdAltitudeY;

        transform.position = Vector3.Lerp(projected, desiredPos, positionLerp * Time.deltaTime);

        float yawOffset = Mathf.Sin(_t * Mathf.PI * 2f * yawSFrequencyHz) * yawSAmplitudeDeg;
        Vector3 baseEuler = leader.rotation.eulerAngles;
        transform.rotation = Quaternion.Slerp(
            transform.rotation,
            Quaternion.Euler(0f, baseEuler.y + yawOffset, 0f),
            4f * Time.deltaTime
        );
    }
}
