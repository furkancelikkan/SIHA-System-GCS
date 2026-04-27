using UnityEngine;
using System.Net.Sockets;
using System.Net;
using System.Collections;

public class UnityVideoSender : MonoBehaviour
{
    public string ipAddress = "127.0.0.1";
    public int port = 5000; // Python'un dinlediği port
    public int width = 640;
    public int height = 480;
    [Range(10, 100)] public int jpegQuality = 40; // Gecikme olmasın diye kaliteyi optimize ettik

    private UdpClient udpClient;
    private IPEndPoint endPoint;
    private Camera cam;
    private RenderTexture renderTexture;
    private Texture2D tex2D;

    void Start()
    {
        udpClient = new UdpClient();
        endPoint = new IPEndPoint(IPAddress.Parse(ipAddress), port);
        cam = GetComponent<Camera>();

        renderTexture = new RenderTexture(width, height, 24);
        tex2D = new Texture2D(width, height, TextureFormat.RGB24, false);
        
        StartCoroutine(SendFrameRoutine());
    }

    IEnumerator SendFrameRoutine()
    {
        while (true)
        {
            // Unity'nin o kareyi çizmesini bekle
            yield return new WaitForEndOfFrame(); 

            // Kameranın görüntüsünü texture içine al
            RenderTexture currentRT = RenderTexture.active;
            cam.targetTexture = renderTexture;
            cam.Render();
            
            RenderTexture.active = renderTexture;
            tex2D.ReadPixels(new Rect(0, 0, width, height), 0, 0);
            tex2D.Apply();
            
            cam.targetTexture = null;
            RenderTexture.active = currentRT;

            // Görüntüyü JPG'e sıkıştır
            byte[] jpgBytes = tex2D.EncodeToJPG(jpegQuality);

            try {
                // Python'a UDP üzerinden fırlat!
                udpClient.Send(jpgBytes, jpgBytes.Length, endPoint);
            } catch {
                // Paket UDP sınırını aşarsa yoksay
            }
        }
    }

    void OnApplicationQuit()
    {
        if (udpClient != null) udpClient.Close();
    }
}