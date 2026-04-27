using UnityEditor;
using UnityEngine;

[CustomEditor(typeof(AquilaAutoConfig))]
public class AquilaAutoConfigEditor : Editor
{
    public override void OnInspectorGUI()
    {
        serializedObject.Update();
        DrawDefaultInspector();
        serializedObject.ApplyModifiedProperties();

        EditorGUILayout.Space();
        if (GUILayout.Button("Setup Now", GUILayout.Height(28)))
        {
            var cfg = (AquilaAutoConfig)target;
            Undo.RecordObject(cfg, "Aquila Setup Now");
            cfg.ApplyConfiguration();
            EditorUtility.SetDirty(cfg);
            if (cfg.gameObject != null)
                EditorUtility.SetDirty(cfg.gameObject);
        }
    }
}
