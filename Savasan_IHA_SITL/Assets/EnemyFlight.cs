using UnityEngine;

public class EnemyFlight : MonoBehaviour
{
    [Header("Uçuş Ayarları")]
    public float speed = 10f;      // Uçağın ileri uçuş hızı
    public float turnSpeed = 15f;  // Uçağın dönüş hızı (Kaçma manevrası)

    void Update()
    {
        // Uçağı burnu yönünde (Z ekseni) sürekli ileri it
        transform.Translate(Vector3.forward * speed * Time.deltaTime);
        
        // Hedefin kameradan hemen kaçıp kaybolmaması için sürekli hafifçe döndür (Geniş bir daire çizer)
        transform.Rotate(Vector3.up * turnSpeed * Time.deltaTime);
    }
}