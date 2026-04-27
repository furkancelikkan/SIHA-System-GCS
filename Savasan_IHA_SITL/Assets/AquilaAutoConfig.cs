using UnityEngine;

#if UNITY_EDITOR
using UnityEditor;
#endif

/// <summary>
/// Editörde uçak köküne ekleyin. "Setup Now" veya tik alanı ile kurulum tetiklenir.
/// </summary>
[ExecuteInEditMode]
[DisallowMultipleComponent]
public class AquilaAutoConfig : MonoBehaviour
{
    [Tooltip("Kamera burna bagli lokal offset.")]
    public Vector3 cameraLocalPosition = new Vector3(0f, 1.5f, 8f);

    public string cameraChildName = "UAV_Camera";
    public string enemyTargetName = "ENEMY";
    public string enemySceneObjectName = "Passenger Aircraft V1";
    public float enemyForwardDistance = 50f;
    public float startAltitudeY = 100f;
    public GameObject enemyPrefab;

    [Tooltip("Inspector'da tikleyin: bir sonraki editör karesinde kurulum çalışır ve tik kalkar.")]
    public bool runSetupFromInspectorTick;

    private const float CameraFov = 60f;

    void Start()
    {
        if (Application.isPlaying)
            ApplyConfiguration();
    }

    public void ApplyConfiguration()
    {
        Transform root = transform;

        Transform camT = root.Find(cameraChildName);
        if (camT == null)
        {
            var go = new GameObject(cameraChildName);
            go.transform.SetParent(root, false);
            camT = go.transform;
#if UNITY_EDITOR
            if (!Application.isPlaying)
                Undo.RegisterCreatedObjectUndo(go, "Aquila UAV_Camera");
#endif
        }

        // Hiyerarsi kilidi: kamera her durumda final objesinin child'i olsun.
        if (camT.parent != root)
            camT.SetParent(root, false);

        camT.localPosition = cameraLocalPosition;
        camT.localRotation = Quaternion.Euler(0f, 0f, 0f);

        Camera cam = camT.GetComponent<Camera>();
        if (cam == null)
            cam = camT.gameObject.AddComponent<Camera>();
        cam.fieldOfView = CameraFov;
        cam.nearClipPlane = 0.01f;
        cam.rect = new Rect(0f, 0f, 1f, 1f);

        if (camT.GetComponent<UnityVideoSender>() == null)
            camT.gameObject.AddComponent<UnityVideoSender>();

        if (root.GetComponent<Rigidbody>() == null)
            root.gameObject.AddComponent<Rigidbody>();

        Rigidbody rb = root.GetComponent<Rigidbody>();
        rb.mass = 2.5f;
        rb.useGravity = true;
        rb.isKinematic = false;

        EnsureMeshColliderConvex(root.gameObject);

        if (root.GetComponent<UnityUdpControlReceiver>() == null)
            root.gameObject.AddComponent<UnityUdpControlReceiver>();

        if (root.GetComponent<UnityTelemetrySender>() == null)
            root.gameObject.AddComponent<UnityTelemetrySender>();

        if (root.GetComponent<AquilaAerodynamics>() == null)
            root.gameObject.AddComponent<AquilaAerodynamics>();

        UnityUdpControlReceiver udp = root.GetComponent<UnityUdpControlReceiver>();
        if (udp != null)
            udp.targetObject = root;

        AquilaGravityArmOnControl gravityArm = root.GetComponent<AquilaGravityArmOnControl>();
        if (gravityArm != null)
            gravityArm.enabled = false;

        root.position = new Vector3(0f, startAltitudeY, 0f);
        EnsureGroundPlaneAtZero();

        EnsureEnemyTarget(root);

#if UNITY_EDITOR
        EditorUtility.SetDirty(root.gameObject);
        if (camT != null)
            EditorUtility.SetDirty(camT.gameObject);
#endif
    }

    private void EnsureEnemyTarget(Transform root)
    {
        GameObject existing = GameObject.Find(enemyTargetName);
        if (existing == null)
            existing = GameObject.Find(enemySceneObjectName);
        if (existing != null)
        {
            existing.name = enemyTargetName;
            existing.transform.position = new Vector3(0f, startAltitudeY, enemyForwardDistance);
            EnemyTargetSway legacySway = existing.GetComponent<EnemyTargetSway>();
            if (legacySway != null)
                legacySway.enabled = false;

            TargetDroneAI ai = existing.GetComponent<TargetDroneAI>();
            if (ai == null)
                ai = existing.AddComponent<TargetDroneAI>();
            ai.leader = root;
            ai.forwardOffsetMeters = 100f;
            ai.holdAltitudeY = startAltitudeY;
            ai.speedKmh = 80f;
            return;
        }

        GameObject prefab = enemyPrefab;
#if UNITY_EDITOR
        if (prefab == null)
        {
            prefab = AssetDatabase.LoadAssetAtPath<GameObject>(
                "Assets/Polyeler/Simple Aircraft Pack/Prefabs/Passenger Aircraft V1.prefab");
        }
#endif
        if (prefab == null)
        {
            Debug.LogWarning("AquilaAutoConfig: Enemy prefab bulunamadi, Enemy_Target olusturulamadi.");
            return;
        }

        Vector3 spawnPos = new Vector3(0f, startAltitudeY, enemyForwardDistance);
        Quaternion spawnRot = root.rotation;

        GameObject enemy;
#if UNITY_EDITOR
        if (!Application.isPlaying)
        {
            enemy = (GameObject)PrefabUtility.InstantiatePrefab(prefab);
            Undo.RegisterCreatedObjectUndo(enemy, "Aquila Enemy_Target");
        }
        else
        {
            enemy = Instantiate(prefab);
        }
#else
        enemy = Instantiate(prefab);
#endif

        enemy.name = enemyTargetName;
        enemy.transform.position = spawnPos;
        enemy.transform.rotation = spawnRot;
        EnemyTargetSway legacy = enemy.GetComponent<EnemyTargetSway>();
        if (legacy != null)
            legacy.enabled = false;

        TargetDroneAI targetAi = enemy.GetComponent<TargetDroneAI>();
        if (targetAi == null)
            targetAi = enemy.AddComponent<TargetDroneAI>();
        targetAi.leader = root;
        targetAi.forwardOffsetMeters = 100f;
        targetAi.holdAltitudeY = startAltitudeY;
        targetAi.speedKmh = 80f;
    }

    private static void EnsureMeshColliderConvex(GameObject rootGo)
    {
        MeshFilter ownMf = rootGo.GetComponent<MeshFilter>();
        Mesh shared = ownMf != null ? ownMf.sharedMesh : null;

        if (shared == null)
        {
            foreach (MeshFilter mf in rootGo.GetComponentsInChildren<MeshFilter>(true))
            {
                if (mf != null && mf.sharedMesh != null)
                {
                    shared = mf.sharedMesh;
                    break;
                }
            }
        }

        MeshCollider mc = rootGo.GetComponent<MeshCollider>();
        if (mc == null)
            mc = rootGo.AddComponent<MeshCollider>();

        if (shared != null)
        {
            mc.sharedMesh = shared;
            mc.convex = true;
        }
        else
        {
            mc.sharedMesh = null;
            mc.convex = false;
            Debug.LogWarning(
                "AquilaAutoConfig: Mesh bulunamadı; MeshCollider boş. Convex için mesh ve Read/Write gerekebilir.");
        }
    }

    private static void EnsureGroundPlaneAtZero()
    {
        GameObject plane = GameObject.Find("Plane");
        if (plane == null)
        {
            Debug.LogWarning("AquilaAutoConfig: 'Plane' objesi bulunamadı.");
            return;
        }

        Vector3 p = plane.transform.position;
        p.y = 0f;
        plane.transform.position = p;

        MeshCollider mc = plane.GetComponent<MeshCollider>();
        if (mc == null)
            mc = plane.AddComponent<MeshCollider>();
        mc.enabled = true;
    }

#if UNITY_EDITOR
    void OnValidate()
    {
        if (!runSetupFromInspectorTick)
            return;

        runSetupFromInspectorTick = false;
        EditorApplication.delayCall += DelayedSetup;
    }

    private void DelayedSetup()
    {
        if (this == null)
            return;

        ApplyConfiguration();
        EditorUtility.SetDirty(this);
    }
#endif
}
