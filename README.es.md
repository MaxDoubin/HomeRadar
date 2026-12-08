<div align="center">

# Home Radar

### Convierte una computadora vieja en un guardián privado para la red de tu casa.

[English](README.md) · **Español**

Descubre qué dispositivos están conectados, bloquea sitios peligrosos, recibe alertas en tiempo real y cuida a tu familia desde un panel fácil de usar. Sin suscripción. Sin cuenta en la nube. De código abierto.

**Creado para el Congressional App Challenge 2026, Distrito 3 de Nevada.**

<img src="docs/images/dashboard.jpg" alt="El panel de Home Radar con una calificación de seguridad A, 10 dispositivos protegidos y ninguna alerta abierta" width="860">

</div>

---

## ¿Qué es Home Radar?

Home Radar es un programa gratuito que vigila la red Wi-Fi de tu casa para que tú no tengas que hacerlo. Lo instalas en una computadora que ya tengas (esa laptop vieja guardada en el clóset sirve muy bien) y desde ahí:

- **Te muestra todo lo que está conectado.** Teléfonos, computadoras, televisores, cámaras, consolas, bocinas inteligentes y más. Si no está seguro de qué es un aparato, te lo dice con honestidad en lugar de inventarlo.
- **Bloquea sitios peligrosos.** Corta las conexiones a dominios conocidos de malware, fraude (phishing) y rastreo antes de que carguen.
- **Te explica el riesgo en palabras sencillas.** Cada dispositivo recibe una puntuación de confianza y el panel te dice *por qué*, no solo un número misterioso.
- **Te avisa cuando algo cambia.** Un dispositivo nuevo en tu red, una conexión sospechosa o un comportamiento fuera de lo normal.
- **Te da controles para la familia.** Horarios para dormir por dispositivo, horas de silencio y pausar el internet de un aparato con un clic.

Home Radar no intenta adivinar contraseñas, no ataca tus dispositivos y no hace escaneos invasivos.

---

## Pruébalo en 60 segundos (modo demostración)

No necesitas configurar tu red ni vincular nada. Con Docker instalado:

```bash
docker run --rm -p 8000:8000 \
  -e HOMERADAR_DEMO_MODE=true \
  -e HOMERADAR_DNS_ENABLED=false \
  -e TZ=America/Los_Angeles \
  ghcr.io/maxdoubin/homeradar:latest
```

`America/Los_Angeles` es la hora de Nevada. Si vives en otra zona, cámbiala por la tuya para que las horas de silencio y los horarios de dormir sigan tu reloj.

Abre <http://127.0.0.1:8000>, ve a **Configuración** y, en el modo de presentación, carga la actividad de ejemplo. Todo lo que agrega el modo demostración aparece marcado como *simulado*.

---

## Descargas

Estos enlaces siempre apuntan a la versión más reciente.

| Plataforma | Descarga recomendada | Notas |
|---|---|---|
| **Windows 10/11, 64 bits** | **[Descargar instalador para Windows](https://github.com/MaxDoubin/HomeRadar/releases/download/latest/HomeRadar-Windows-x64-Setup.exe)** | Instalador guiado con acceso en el menú Inicio y, si quieres, en el escritorio. |
| **Mac con Apple Silicon** | **[Descargar para M1, M2, M3, M4 o más nuevo](https://github.com/MaxDoubin/HomeRadar/releases/download/latest/HomeRadar-macOS-Apple-Silicon.dmg)** | Versión nativa ARM64. |
| **Mac con procesador Intel** | **[Descargar para Mac Intel](https://github.com/MaxDoubin/HomeRadar/releases/download/latest/HomeRadar-macOS-Intel.dmg)** | Versión nativa x86_64. |
| **Linux, portátil** | **[Descargar AppImage](https://github.com/MaxDoubin/HomeRadar/releases/download/latest/HomeRadar-Linux-x86_64.AppImage)** | Funciona en la mayoría de las distribuciones modernas de 64 bits. |
| **Ubuntu o Debian** | **[Descargar paquete DEB](https://github.com/MaxDoubin/HomeRadar/releases/download/latest/HomeRadar-Linux-amd64.deb)** | Se instala con el gestor de paquetes del sistema. |
| **Android 8 o más nuevo** | **[Descargar APK para Android](https://github.com/MaxDoubin/HomeRadar/releases/download/latest/HomeRadar-Android.apk)** | App de acompañamiento. Es una **versión de prueba (debug)**, no una versión de tienda. Hay que vincularla con un Home Radar que ya esté funcionando. |
| **iPhone o iPad (desarrolladores)** | **[Descargar código para Xcode](https://github.com/MaxDoubin/HomeRadar/releases/download/latest/HomeRadar-iOS-Xcode-Source.tar.gz)** | Apple exige firmar la app para instalarla directamente. Ábrela y fírmala en Xcode. |
| **Sumas de verificación** | **[Descargar sumas SHA-256](https://github.com/MaxDoubin/HomeRadar/releases/download/latest/SHA256SUMS.txt)** | Para comprobar que tu descarga es auténtica. |

[Ver todas las versiones y archivos](https://github.com/MaxDoubin/HomeRadar/releases)

> **¿App de escritorio o equipo dedicado?** Las apps para Windows, Mac y Linux son la forma más fácil de conocer Home Radar en tu propia computadora. Para proteger **toda la casa** las 24 horas (bloqueo de sitios para todos los dispositivos y detección en toda la red), instálalo en una computadora con Linux que se quede siempre encendida, como se explica más abajo.

### La primera vez que lo abras

Home Radar es un proyecto comunitario de código abierto y todavía no está firmado con certificados comerciales de Apple o Microsoft, así que tu sistema puede mostrarte una advertencia. Es normal.

- **Mac:** abre el DMG, arrastra Home Radar a Aplicaciones, luego haz clic derecho sobre la app y elige **Abrir**. Si macOS la bloquea, ve a **Configuración del Sistema → Privacidad y seguridad → Abrir de todos modos**.
- **Windows:** SmartScreen puede decir que no reconoce la app. Verifica la suma de verificación, elige **Más información** y luego **Ejecutar de todas formas**.
- **Linux (AppImage):** ejecuta `chmod +x HomeRadar-Linux-x86_64.AppImage` y ábrelo.
- **Android:** permite instalar apps desde el navegador o el administrador de archivos que usaste para descargar el APK.

---

## Las formas más rápidas de instalarlo para toda la casa

Las tres opciones necesitan una computadora con Linux. ¿Nunca has instalado Linux? La [guía para laptops viejas](docs/OLD_LAPTOP_GUIDE.md) (en inglés) te lleva paso a paso.

### Opción 1: Docker Compose

Necesitas Docker Engine y el complemento Docker Compose.

```bash
git clone https://github.com/MaxDoubin/HomeRadar.git
cd HomeRadar
cp .env.example .env
docker compose --env-file .env -f docker/docker-compose.yml up -d
```

### Opción 2: Imagen de Docker ya publicada

```bash
docker run -d \
  --name homeradar \
  --restart unless-stopped \
  --init \
  --network host \
  --cap-drop ALL \
  --cap-add NET_BIND_SERVICE \
  --cap-add NET_RAW \
  --cap-add SETUID \
  --cap-add SETGID \
  --cap-add SETPCAP \
  --security-opt no-new-privileges:true \
  --read-only \
  --tmpfs /tmp:size=64m,mode=1777 \
  -e TZ=America/Los_Angeles \
  -v homeradar-data:/data \
  ghcr.io/maxdoubin/homeradar:latest
```

### Opción 3: Servicio nativo en Debian

```bash
git clone https://github.com/MaxDoubin/HomeRadar.git
cd HomeRadar
sudo ./scripts/setup.sh
```

### Abre el panel

En la misma computadora donde lo instalaste, abre `http://127.0.0.1:8000` en el navegador y Home Radar te guiará por la configuración inicial.

Desde otro dispositivo de tu casa (tu teléfono, por ejemplo), abre `http://<dirección-del-equipo>:8000`. Te pedirá un **código de vinculación** de seis dígitos que se usa una sola vez y vence a los diez minutos. Así nadie más en tu red puede entrar a tu panel sin tu permiso.

Todos los detalles están en la [guía de instalación](docs/INSTALL.md) (en inglés).

---

## Cómo conectar tus dispositivos a Home Radar (DNS)

Para que Home Radar pueda bloquear sitios peligrosos, tus dispositivos tienen que usarlo como su **servidor DNS**. El DNS es como el directorio telefónico de internet: cada vez que abres una página, tu dispositivo pregunta "¿dónde queda este sitio?". Si le pregunta a Home Radar, Home Radar puede negarse a contestar cuando el sitio es peligroso.

**No cambies toda la casa de un jalón.** Hazlo con calma, en este orden:

1. **Anota la dirección de tu Home Radar.** Es la dirección IP de la computadora donde lo instalaste, por ejemplo `192.168.1.50`. En Linux la ves con el comando `hostname -I`. En tu router, resérvale una dirección fija (reserva DHCP) para que nunca cambie.
2. **Revisa que todo esté sano.** Abre `http://<dirección-del-equipo>:8000/health` y confirma que el servicio y la base de datos estén bien. Echa un vistazo a la lista de dispositivos.
3. **Prueba con un solo dispositivo.** En un teléfono o computadora, entra a los ajustes de Wi-Fi, cambia el DNS a "manual" y escribe la dirección de tu Home Radar.
4. **Navega como siempre.** Confirma que tus páginas de costumbre cargan bien y que las consultas aparecen en el panel.
5. **Ahora sí, toda la casa.** Entra a la configuración de tu router y, en la sección de DHCP, pon la dirección de tu Home Radar como **servidor DNS**. Los demás dispositivos lo irán tomando solos al reconectarse.
6. **Guarda el valor anterior.** Antes de cambiar el DNS del router, apunta el que tenía. Si algo falla o la computadora de Home Radar se apaga, lo vuelves a poner y todo regresa a como estaba.

Ten en cuenta:

- Si la computadora de Home Radar está apagada, los dispositivos que solo usan su DNS pueden quedarse sin poder abrir páginas por un rato. Por eso conviene dejarla siempre encendida y conectada al router por cable.
- El bloqueo por DNS no detiene a una app que se conecta directo a una dirección IP sin preguntar por el nombre del sitio.
- Las apps de escritorio (Windows, Mac) no ofrecen el servicio de DNS a la casa de forma predeterminada. Para proteger a toda la familia, usa la instalación en Linux.

¿Algo no funciona? Consulta la [solución de problemas](docs/TROUBLESHOOTING.md) (en inglés).

---

## Cómo poner el panel en español

El panel de Home Radar ya viene en español. Si tu navegador está en español, lo más probable es que se muestre así desde el principio. Si lo ves en inglés:

1. Busca el selector **Language · Idioma** en la barra lateral del panel.
2. Elige **Español**.

También lo encuentras en **Settings → Household** (**Configuración → Hogar**). El cambio se aplica al instante y se guarda en ese dispositivo, así que cada persona de la familia puede usar el idioma que prefiera en su propio teléfono o computadora.

---

## Nuestra promesa de privacidad

La información de tu familia se queda en tu casa.

- **Todo se guarda en tu equipo.** El historial de tu red y la lista de tus dispositivos viven en una base de datos local, en la computadora donde instalaste Home Radar. No hay cuenta en la nube ni servidores nuestros.
- **Sin suscripción y sin letra chiquita.** Home Radar es gratis y de código abierto bajo la [licencia MIT](LICENSE). Cualquiera puede revisar exactamente qué hace.
- **Lo que sale de tu casa, lo decides tú.** Las consultas de reputación con AbuseIPDB y los correos de resumen son opcionales.
- **Tu panel es tuyo.** Cada navegador o teléfono tiene que vincularse con un código antes de poder ver datos sensibles o cambiar algo.
- **No guardamos datos para siempre.** De forma predeterminada, el historial de DNS y de tráfico se conserva 30 días y las alertas resueltas, 180 días.

Home Radar está pensado para la red de tu casa. No lo publiques directamente en internet; lee [SECURITY.md](SECURITY.md) (en inglés) antes de abrirlo más allá de tu red de confianza.

---

## Documentación

La documentación detallada está en inglés por ahora.

- [Instalación y cómo revertir el DNS](docs/INSTALL.md)
- [Guía para laptops viejas](docs/OLD_LAPTOP_GUIDE.md)
- [Inicio rápido para evaluadores](docs/EVALUATOR_QUICKSTART.md)
- [Solución de problemas](docs/TROUBLESHOOTING.md)
- [Referencia de configuración](docs/CONFIGURATION.md)
- [Cómo se calcula la puntuación de confianza](docs/TRUST_SCORE.md)
- [Arquitectura](docs/ARCHITECTURE.md)
- [Identificación de dispositivos](docs/DEVICE_FINGERPRINTING.md)
- [Seguridad](SECURITY.md)
- [Registro de cambios](CHANGELOG.md)
- [Cómo contribuir](docs/CONTRIBUTING.md)
- [README completo en inglés](README.md)

## Licencia

Home Radar se publica bajo la [licencia MIT](LICENSE).
