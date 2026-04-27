using UnityEngine;

/// <summary>
/// Rakip hedefi ileri taşırken hafif saga-sola yalpalatir (YOLO takip testi).
/// </summary>
[DisallowMultipleComponent]
public class EnemyTargetSway : MonoBehaviour
{
    [Header("Formasyon / Loiter")]
    public Transform leader;
    public float forwardDistance = 50f;
    public float heightMeters = 100f;
    public bool useLoiter = true;
    public float loiterRadius = 50f;
    public float loiterAngularSpeedDeg = 10f;

    private float _orbitAngleDeg;

    void Start()
    {
        transform.position = new Vector3(0f, heightMeters, forwardDistance);
        _orbitAngleDeg = 0f;
    }

    void Update()
    {
        if (leader == null)
            return;

        Vector3 leaderForward = leader.forward.sqrMagnitude > 0.001f ? leader.forward.normalized : Vector3.forward;
        Vector3 offset = leaderForward * forwardDistance;

        if (useLoiter)
        {
            _orbitAngleDeg += loiterAngularSpeedDeg * Time.deltaTime;
            if (_orbitAngleDeg > 360f)
                _orbitAngleDeg -= 360f;
            offset = Quaternion.AngleAxis(_orbitAngleDeg, Vector3.up) * (leaderForward * loiterRadius);
        }

        Vector3 desiredPos = leader.position + offset;
        desiredPos.y = heightMeters;
        transform.position = Vector3.Lerp(transform.position, desiredPos, 6f * Time.deltaTime);

        Vector3 lookDir = (leader.position - transform.position);
        lookDir.y = 0f;
        if (lookDir.sqrMagnitude > 0.001f)
            transform.rotation = Quaternion.Slerp(transform.rotation, Quaternion.LookRotation(lookDir.normalized, Vector3.up), 4f * Time.deltaTime);
    }
}
