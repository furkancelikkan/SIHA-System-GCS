using UnityEngine;

/// <summary>
/// Final uçak için temel aerodinamik model:
/// thrust + lift + drag + torque tabanlı kontrol.
/// </summary>
[DisallowMultipleComponent]
[RequireComponent(typeof(Rigidbody))]
public class AquilaAerodynamics : MonoBehaviour
{
    [Header("Engine / Thrust")]
    public float maxThrustNewton = 180f;
    [Range(0f, 1f)] public float throttle = 0.8f;
    public float throttleResponse = 1.5f;
    public float initialSpeedMps = 25f;
    public float initialAltitudeY = 100f;

    [Header("Lift / Stall")]
    public float liftCoefficient = 0.06f;
    public float wingArea = 1.4f;
    public float airDensity = 1.225f;
    public float stallSpeedMps = 12f;
    public float stallNoseDropTorque = 18f;

    [Header("Drag")]
    public float dragCoefficient = 0.018f;
    public float inducedDragFactor = 0.0008f;

    [Header("Hover Assist")]
    [Tooltip("Testte ilk stabilite icin sabit yukari kuvvet (N).")]
    public float hoverAssistNewton = 24f;

    [Header("Control Torque")]
    public UnityUdpControlReceiver controlReceiver;
    public float pitchTorque = 65f;
    public float yawTorque = 45f;
    public float rollStability = 8f;
    public float commandDeadband = 0.02f;

    [Header("Camera Lock")]
    public string cameraName = "UAV_Camera";
    public Vector3 cameraLocalPosition = new Vector3(0f, 1.5f, 8f);
    public Vector3 cameraLocalEuler = new Vector3(0f, 0f, 0f);
    public float cameraFov = 60f;

    private Rigidbody _rb;
    private float _currentThrottle;

    void Awake()
    {
        _rb = GetComponent<Rigidbody>();
        if (controlReceiver == null)
            controlReceiver = GetComponent<UnityUdpControlReceiver>();
    }

    void Start()
    {
        // Fizik tabanlı uçuş: rigidbody kuvvetleri alabilsin.
        _rb.isKinematic = false;
        _rb.useGravity = true;

        Vector3 p = transform.position;
        transform.position = new Vector3(p.x, initialAltitudeY, p.z);

        // Stabil test başlangıcı: uçak havada ve stall üstü hızda başlar.
        Vector3 vel = _rb.linearVelocity;
        if (vel.magnitude < initialSpeedMps)
            _rb.linearVelocity = transform.forward * initialSpeedMps;

        MountCamera();
    }

    void FixedUpdate()
    {
        if (_rb == null)
            return;

        float dt = Time.fixedDeltaTime;
        _currentThrottle = Mathf.MoveTowards(_currentThrottle, throttle, throttleResponse * dt);

        Vector3 v = _rb.linearVelocity;
        float speed = v.magnitude;

        ApplyThrust();
        ApplyLift(speed);
        ApplyDrag(speed, v);
        _rb.AddForce(Vector3.up * hoverAssistNewton, ForceMode.Force);
        ApplyControlTorques(speed);
        ApplyRollDamping();
    }

    private void ApplyThrust()
    {
        float thrust = Mathf.Clamp01(_currentThrottle) * maxThrustNewton;
        _rb.AddForce(transform.forward * thrust, ForceMode.Force);
    }

    private void ApplyLift(float speed)
    {
        // L = 1/2 * rho * v^2 * S * Cl
        float lift = 0.5f * airDensity * speed * speed * wingArea * liftCoefficient;
        float stallFactor = Mathf.Clamp01((speed - stallSpeedMps) / Mathf.Max(0.1f, stallSpeedMps));
        float effectiveLift = lift * stallFactor;
        _rb.AddForce(transform.up * effectiveLift, ForceMode.Force);

        if (speed < stallSpeedMps)
        {
            float deficit = (stallSpeedMps - speed) / Mathf.Max(0.1f, stallSpeedMps);
            _rb.AddTorque(transform.right * (stallNoseDropTorque * deficit), ForceMode.Force);
        }
    }

    private void ApplyDrag(float speed, Vector3 velocity)
    {
        if (speed <= 0.01f)
            return;

        float parasiticDrag = dragCoefficient * speed * speed;
        float inducedDrag = inducedDragFactor * speed * speed;
        float totalDrag = parasiticDrag + inducedDrag;
        _rb.AddForce(-velocity.normalized * totalDrag, ForceMode.Force);
    }

    private void ApplyControlTorques(float speed)
    {
        float yawInput = 0f;
        float pitchInput = 0f;

        if (controlReceiver != null && controlReceiver.HasRecentPacket(0.5f))
        {
            yawInput = Mathf.Clamp(controlReceiver.LatestYawCommand / 100f, -1f, 1f);
            pitchInput = Mathf.Clamp(controlReceiver.LatestPitchCommand / 100f, -1f, 1f);
        }

        if (Mathf.Abs(yawInput) < commandDeadband) yawInput = 0f;
        if (Mathf.Abs(pitchInput) < commandDeadband) pitchInput = 0f;

        float authority = Mathf.Clamp01(speed / Mathf.Max(0.1f, stallSpeedMps));
        Vector3 torque =
            (transform.right * (-pitchInput * pitchTorque)) +   // elevator
            (transform.up * (yawInput * yawTorque));             // rudder/aileron mix
        _rb.AddTorque(torque * authority, ForceMode.Force);
    }

    private void ApplyRollDamping()
    {
        Vector3 localAngVel = transform.InverseTransformDirection(_rb.angularVelocity);
        float rollRate = localAngVel.z;
        _rb.AddTorque(transform.forward * (-rollRate * rollStability), ForceMode.Force);
    }

    private void MountCamera()
    {
        Transform camT = transform.Find(cameraName);
        if (camT == null)
        {
            GameObject go = new GameObject(cameraName);
            go.transform.SetParent(transform, false);
            camT = go.transform;
        }
        else if (camT.parent != transform)
        {
            camT.SetParent(transform, false);
        }

        camT.localPosition = cameraLocalPosition;
        camT.localRotation = Quaternion.Euler(cameraLocalEuler);

        Camera cam = camT.GetComponent<Camera>();
        if (cam == null)
            cam = camT.gameObject.AddComponent<Camera>();
        cam.fieldOfView = cameraFov;
        cam.nearClipPlane = 0.01f;
        cam.rect = new Rect(0f, 0f, 1f, 1f);

        if (camT.GetComponent<UnityVideoSender>() == null)
            camT.gameObject.AddComponent<UnityVideoSender>();
    }
}
