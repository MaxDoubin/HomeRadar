<div align="center">

# Home Radar

### Convierte una computadora vieja en un guardián privado para la red de tu casa.

[English](README.md) · **Español**

Mira todos los dispositivos de tu Wi-Fi, bloquea sitios peligrosos y los que no quieres en casa, pon hora de dormir y pausas para los niños, y recibe respuestas en palabras sencillas. En español y en inglés. Sin suscripción. Sin cuenta en la nube. De código abierto.

**Tercer lugar en el Congressional App Challenge 2026, Distrito 3 de Nevada.** La versión 2.0 es la renovación hecha después de la competencia.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/home-es-dark.webp">
  <img src="docs/images/home-es-light.webp" alt="La página de inicio de Home Radar con una casa simulada: calificación de seguridad A, 4 de 5 dispositivos protegidos, 3 amenazas detenidas hoy y los pasos para subir la calificación." width="860">
</picture>

<sub>Todas las imágenes muestran la casa de demostración. Sus dispositivos y su actividad son simulados.</sub>

</div>

---

## ¿Qué es Home Radar?

Home Radar es un programa gratuito que cuida la red Wi-Fi de tu casa. Lo instalas en una computadora que ya tengas (esa laptop vieja guardada en el clóset sirve muy bien). Cuando tus dispositivos lo usan para buscar los nombres de los sitios web (un solo ajuste en tu router), Home Radar puede:

- **Mostrarte lo que está conectado.** Teléfonos, televisores, cámaras, consolas y los aparatos que ya ni recordabas, cada uno con una puntuación de confianza y sus motivos en palabras sencillas. Si no está seguro de qué es un aparato, te lo dice con honestidad en lugar de inventarlo.
- **Detener sitios conocidos de malware y fraude (phishing)**, y bloquear anuncios y rastreadores. También puedes apagar tipos completos de sitios para la casa, una persona o un dispositivo: contenido para adultos, apuestas, redes sociales, videojuegos, streaming.
- **Dar a los niños una hora de dormir y un botón de pausa.** Por dispositivo, o por persona en todos sus dispositivos, con horarios distintos para noches de escuela y fines de semana.
- **Activar la búsqueda segura** en Google, Bing y DuckDuckGo, y el Modo restringido en YouTube, en cualquier navegador o app de un dispositivo que use Home Radar, sin instalar nada.
- **Retener los dispositivos nuevos hasta que los apruebes** (opcional), con pases de invitado para las visitas.
- **Contarte qué pasó**, en orden y con palabras normales, y responder "¿es el Wi-Fi o es el internet?" cuando todo va lento.
- **Guardar los datos de tu familia en tu casa.** Tú decides cuánto tiempo se conservan, y puedes descargarlos o borrarlos.

| En el teléfono | Los dispositivos de cada persona | Quién te rastrea |
|---|---|---|
| <img src="docs/images/home-phone-es-light.webp" alt="Página de inicio en un teléfono: calificación A, 4 de 5 dispositivos protegidos y un botón para terminar la configuración. Datos simulados." width="250"> | <img src="docs/images/family-phone-es-dark.webp" alt="Página Familia en un teléfono, en modo oscuro: tarjetas de Mom y Leo con sus dispositivos, horas de dormir y lo que se bloquea, y botones para pausar el internet. Datos simulados." width="250"> | <img src="docs/images/privacy-phone-es-light.webp" alt="Página Privacidad en un teléfono: 7 empresas de rastreo detectadas en las últimas 24 horas, con cuántas solicitudes hizo cada una y cuántas se bloquearon. Datos simulados." width="250"> |

Home Radar no intenta adivinar contraseñas, no ataca tus dispositivos y no hace escaneos invasivos.

¿Empiezas desde cero? Lee la **[guía familiar](docs/es/GUIA_FAMILIAR.md)** ([in English](docs/FAMILY_GUIDE.md)). Explica cada función sin términos de redes y dice con honestidad lo que Home Radar no puede hacer.

---

## Pruébalo con una casa de mentira

Un solo comando abre el Home Radar de verdad con cinco dispositivos simulados, solo en tu computadora. No toca tu red (de internet solo baja listas públicas y comprueba que la conexión funciona), no hay que vincular nada y borra todo lo que creó cuando lo detienes con Ctrl+C. Necesita Python 3.11 o más nuevo y, la primera vez, Node.js 20 o más nuevo para armar el panel:

```bash
git clone https://github.com/MaxDoubin/HomeRadar.git
cd HomeRadar
python3 scripts/demo.py
```

El navegador se abre solo. En Windows escribe `python` en lugar de `python3`.

O con Docker:

```bash
docker run --rm -p 127.0.0.1:8000:8000 \
  -e HOMERADAR_DEMO_MODE=true \
  -e HOMERADAR_DEMO_SEED=true \
  -e HOMERADAR_DNS_ENABLED=false \
  ghcr.io/maxdoubin/homeradar:latest
```

Después abre <http://127.0.0.1:8000>. Quien visita esta versión puede ver todo, pero no cambiar la configuración. La imagen publicada trae la casa de mentira desde la versión 2.0; mientras no se publique, primero arma la imagen desde esta carpeta (`docker build -t homeradar -f docker/Dockerfile .`) y escribe `homeradar` en lugar de la última línea.

El modo demostración deja que cualquier visitante vea el panel sin vincularse, así que nunca lo actives en el Home Radar de una casa real.

¿Eres juez, docente o evaluador? El [recorrido de cinco minutos](docs/es/RECORRIDO_RAPIDO.md) dice qué tocar y qué demuestra cada paso. Si quieres aprender a programar con este proyecto, el [recorrido por el código](docs/es/RECORRIDO_CODIGO.md) tiene diez paradas con ejercicios. El resumen de [qué cambió en la 2.0 y cómo se verificó](docs/overhaul/RESULTS.md) está en inglés.

---

## Novedades de la versión 2.0

Después de la competencia se auditó todo el proyecto, área por área ([registro de la auditoría](docs/overhaul/README.md), en inglés), y la 2.0 se construyó a partir de lo que se encontró. Todavía no se ha publicado; la lista completa está en el [registro de cambios](CHANGELOG.md).

- **Números honestos.** Solo las amenazas reales se llaman amenazas. Los anuncios y rastreadores bloqueados, las horas de dormir y las pausas se cuentan aparte, como decisiones de la familia. La puntuación de cada dispositivo empieza en 100 y solo baja por problemas concretos que se pueden arreglar, y la calificación de la casa viene con lo que la subiría.
- **Protección que puedes comprobar.** La página Protección muestra qué dispositivos de verdad usan Home Radar, hace una prueba y te guía paso a paso para configurar el DNS, con una hoja para imprimir. **Revisar un sitio web** te dice si un sitio se bloquearía y por qué, y te deja permitirlo.
- **Controles para la familia.** Una página Familia con personas y sus dispositivos, pausas con tiempo, horas de dormir para noches de escuela y fines de semana, aprobación de dispositivos nuevos y pases de invitado, búsqueda segura, Modo restringido de YouTube y **Qué bloquear**: tipos de sitios que enciendes o apagas para la casa, una persona o un dispositivo.
- **Más difícil de saltarse.** Detecta los dispositivos que buscan un DNS cifrado externo, y puede bloquearlo.
- **Qué pasó, y ¿está bien el internet?** Una línea de tiempo de la actividad, un resumen y un correo semanales, la salud del internet con historial de cortes, y una revisión del router que solo lee.
- **Tus datos.** Mira cada servicio externo con el que habla Home Radar, decide cuánto tiempo se guarda el historial, descárgalo, bórralo.
- **Español, modo oscuro, teléfonos, accesibilidad.** Selector de idioma, temas automático, claro y oscuro, un diseño para teléfono que llega a todas las páginas, atajos de teclado y soporte para lectores de pantalla.
- **Una revisión de seguridad del propio Home Radar.** Se atacó la interfaz de administración con dos herramientas de pruebas (fuzzing) y se reforzó; [SECURITY.md](SECURITY.md) (en inglés) lista lo que se encontró y se arregló.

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

- **Mac:** abre el DMG, arrastra Home Radar a Aplicaciones, luego haz clic derecho sobre la app y elige **Abrir**. Si macOS la bloquea, ve a **Configuración del Sistema → Privacidad y seguridad → Abrir de todos modos**. Cuando tu Mac pregunte si Home Radar puede buscar dispositivos en tu red, elige **Permitir**; sin ese permiso Home Radar [no puede ver tu casa](docs/es/SOLUCION_DE_PROBLEMAS.md#tu-mac-no-le-da-permiso-a-home-radar).
- **Windows:** SmartScreen puede decir que no reconoce la app. Verifica la suma de verificación, elige **Más información** y luego **Ejecutar de todas formas**.
- **Linux (AppImage):** ejecuta `chmod +x HomeRadar-Linux-x86_64.AppImage` y ábrelo. En Ubuntu 23.10 y posteriores, el sistema no permite que una AppImage use el aislamiento del navegador, así que la app se abre sin esa capa adicional. Solo muestra tu propio panel local. El paquete `.deb` configura el permiso necesario; en Ubuntu y Debian es la mejor opción.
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

En `.env` puedes poner tu zona horaria (`TZ`), que usan los horarios de dormir. También puedes elegirla después en el panel, en **Configuración → Reloj del hogar**.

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

Cambia `America/Los_Angeles` (la hora de Nevada) por tu zona.

### Opción 3: Servicio nativo en Debian

```bash
git clone https://github.com/MaxDoubin/HomeRadar.git
cd HomeRadar
sudo ./scripts/setup.sh
```

Para Debian 12 y 13, Ubuntu 24.04 y versiones más nuevas. El instalador trae lo que necesita. Para actualizar, ejecuta `git pull` y otra vez el instalador.

**¿Ya usas la versión 1.x?** [Cómo actualizar desde 1.x](docs/INSTALL.md#upgrading-from-1x) (en inglés) explica qué se conserva, qué vas a notar y cómo volver atrás.

### Abre el panel

En la misma computadora donde lo instalaste, abre `http://127.0.0.1:8000` en el navegador y Home Radar te guiará por la configuración inicial.

Desde otro dispositivo de tu casa (tu teléfono, por ejemplo), abre `http://<dirección-del-equipo>:8000`. Te pedirá un **código de vinculación** de seis dígitos que se usa una sola vez y vence a los diez minutos. Lo generas en **Configuración → Teléfonos y tabletas**, en un navegador que ya esté dentro. Así nadie más en tu red puede entrar a tu panel sin tu permiso: un dispositivo sin vincular solo puede ver que Home Radar está encendido. Después de cinco códigos equivocados, ese dispositivo tiene que esperar cinco minutos.

Todos los detalles están en la [guía de instalación](docs/INSTALL.md) (en inglés).

---

## Cómo conectar tus dispositivos a Home Radar (DNS)

Para que Home Radar pueda bloquear sitios peligrosos, tus dispositivos tienen que usarlo como su **servidor DNS**. El DNS es como el directorio telefónico de internet: cada vez que abres una página, tu dispositivo pregunta "¿dónde queda este sitio?". Si le pregunta a Home Radar, Home Radar puede negarse a contestar cuando el sitio es peligroso.

**No cambies toda la casa de un jalón.** Hazlo con calma, en este orden:

1. **Anota la dirección de tu Home Radar.** Es la dirección IP de la computadora donde lo instalaste, por ejemplo `192.168.1.50`. En Linux la ves con el comando `hostname -I`. En tu router, resérvale una dirección fija (reserva DHCP) para que nunca cambie.
2. **Echa un vistazo a la lista de dispositivos** en la página Dispositivos y revisa los que no conozcas.
3. **Prueba con un solo dispositivo.** En un teléfono o computadora, entra a los ajustes de Wi-Fi, cambia el DNS a "manual" y escribe la dirección de tu Home Radar.
4. **Navega como siempre.** Confirma que tus páginas de costumbre cargan bien. En el panel, abre la página **Protección** y usa **Probar mi protección**.
5. **Ahora sí, toda la casa.** Entra a la configuración de tu router, anota primero el DNS que tiene y, en la sección de DHCP, pon la dirección de tu Home Radar como **servidor DNS**. Los demás dispositivos lo irán tomando solos al reconectarse.
6. **Guarda a mano el valor anterior.** Si algo falla o la computadora de Home Radar se apaga, lo vuelves a poner y todo regresa a como estaba.

Ten en cuenta:

- Si la computadora de Home Radar está apagada, los dispositivos que solo usan su DNS no pueden abrir páginas hasta que la enciendas o pongas de nuevo el DNS anterior en el router. Por eso conviene dejarla siempre encendida y conectada al router por cable.
- Un dispositivo solo queda filtrado si usa Home Radar como DNS. La página Protección te muestra cuáles lo hacen.
- El bloqueo por DNS no detiene a una app que se conecta directo a una dirección IP sin preguntar por el nombre del sitio, ni a un dispositivo que usa una VPN o un DNS cifrado propio que Home Radar no reconoce.
- Una pausa o una hora de dormir detiene las búsquedas nuevas, igual que bloquear un dispositivo: sigue conectado al Wi-Fi, pero los sitios web y la mayoría de las apps dejan de funcionar en él mientras use Home Radar. Los sitios siempre permitidos se abren también a la hora de dormir, pero no durante una pausa. Una app que ya estaba conectada puede seguir un rato, y un teléfono con datos móviles ya no está en tu red.
- Las apps de escritorio (Windows, Mac) no ofrecen el servicio de DNS a la casa de forma predeterminada. Para proteger a toda la familia, usa la instalación en Linux.

¿Algo no funciona? Consulta la [solución de problemas](docs/es/SOLUCION_DE_PROBLEMAS.md) (más temas [en inglés](docs/TROUBLESHOOTING.md)).

---

## Cómo poner el panel en español

El panel de Home Radar ya viene en español. Si tu navegador está en español, lo más probable es que se muestre así desde el principio. Si lo ves en inglés:

1. Busca el selector **Language · Idioma** al final de la barra lateral del panel.
2. Elige **Español**.

También lo encuentras en **Settings → Household** (**Configuración → Hogar**). El cambio se aplica al instante y se guarda en ese dispositivo, así que cada persona de la familia puede usar el idioma que prefiera en su propio teléfono o computadora.

---

## Nuestra promesa de privacidad

La información de tu familia se queda en tu casa.

- **Todo se guarda en tu computadora.** El historial de tu red y la lista de tus dispositivos viven en una base de datos local, en la computadora donde instalaste Home Radar. No hay cuenta en la nube ni servidores nuestros.
- **Sin suscripción y sin letra chiquita.** Home Radar es gratis y de código abierto bajo la [licencia MIT](LICENSE). Cualquiera puede revisar exactamente qué hace.
- **Lo que sale de tu casa, lo decides tú.** Las consultas de reputación con AbuseIPDB y los correos de resumen son opcionales. La pestaña Privacidad de la página Protección lista cada servicio externo con el que habla Home Radar, qué le envía y cómo apagarlo.
- **Tu panel es tuyo.** Cada navegador o teléfono tiene que vincularse con un código antes de poder ver datos sensibles o cambiar algo.
- **No guardamos datos para siempre.** De forma predeterminada, el historial de búsquedas de sitios se conserva 30 días, las alertas 180 días y las revisiones de internet 14 días. Las alertas abiertas se quedan hasta que alguien las atiende. Puedes cambiar esos plazos, descargar tus datos o borrar el historial desde la página Privacidad; las copias de seguridad anteriores lo conservan hasta que otras más nuevas las reemplacen.

Home Radar está pensado para la red de tu casa. No lo publiques directamente en internet; lee [SECURITY.md](SECURITY.md) (en inglés) antes de abrirlo más allá de tu red de confianza.

---

## Listas de bloqueo y sus licencias

El código propio de Home Radar tiene licencia MIT. Las listas grandes de bloqueo **no forman parte de este repositorio ni de ninguna descarga de Home Radar**. Cada instalación las descarga de sus autores cuando está funcionando, a tu propia computadora, y las guarda en su carpeta de datos. Siguen bajo sus propias licencias:

| Lista | Para qué se usa | Licencia que declara su autor |
|---|---|---|
| [StevenBlack/hosts](https://github.com/StevenBlack/hosts) | Anuncios y rastreadores; sus extensiones de pornografía y apuestas para esas categorías | MIT |
| [OISD big](https://oisd.nl) | Anuncios y rastreadores | GPL-3.0, según el proyecto OISD |
| [HaGeZi DNS blocklists](https://github.com/hagezi/dns-blocklists): amenazas (versión media), NSFW, apuestas (versión media), redes sociales | Malware y phishing, contenido para adultos, apuestas, redes sociales | GPL-3.0 |

Dicho de forma sencilla, y sin ser asesoría legal:

- Home Radar lee esas listas como datos. No las copia en su código, en su imagen de Docker, en sus instaladores ni en sus versiones publicadas.
- Si tú redistribuyes una lista, por ejemplo armando una imagen que ya la trae adentro, la licencia de esa lista aplica a tu copia; léela antes.
- Las listas pequeñas incluidas (los servicios más grandes de redes sociales, videojuegos y streaming, unos cuantos sitios de adultos y de apuestas, y la tabla de empresas de rastreo) se escribieron para este proyecto.
- La lista URLhaus de abuse.ch ya no se descarga, porque ahora pide una clave personal. En su lugar se usa la lista de amenazas de HaGeZi.

Lo mismo, con más detalle, está en [NOTICE.md](NOTICE.md) (en inglés).

---

## Estado del proyecto

Home Radar está en la versión 2.0.0, que **todavía no se ha publicado**.

Lo que todavía falta o conviene saber:

- Home Radar reenvía las búsquedas a internet por DNS normal (puerto 53), sin cifrar, y el panel usa HTTP sin cifrar dentro de tu red.
- Antes de llamarlo listo para producción, todavía falta validarlo en redes reales con varias computadoras viejas y hacer una prueba de una semana completa en una casa. Las pruebas de carga se hicieron solo en parte ([docs/perf/SUMMARY.md](docs/perf/SUMMARY.md), en inglés).

---

## Documentación

En español:

- [Guía familiar](docs/es/GUIA_FAMILIAR.md)
- [Recorrido de cinco minutos para jueces y docentes](docs/es/RECORRIDO_RAPIDO.md)
- [Recorrido por el código en diez paradas](docs/es/RECORRIDO_CODIGO.md)

En inglés por ahora:

- [Instalación y cómo revertir el DNS](docs/INSTALL.md)
- [Guía para laptops viejas](docs/OLD_LAPTOP_GUIDE.md)
- [Solución de problemas](docs/es/SOLUCION_DE_PROBLEMAS.md) ([en inglés](docs/TROUBLESHOOTING.md))
- [Referencia de configuración](docs/CONFIGURATION.md)
- [Seguridad: modelo de amenazas y estado](SECURITY.md)
- [Registro de cambios](CHANGELOG.md)
- [Avisos de terceros](NOTICE.md)
- [Qué cambió en la 2.0 y cómo se verificó](docs/overhaul/RESULTS.md)
- [Cómo se calculan las puntuaciones](docs/TRUST_SCORE.md)
- [Arquitectura](docs/ARCHITECTURE.md)
- [Identificación de dispositivos](docs/DEVICE_FINGERPRINTING.md)
- [Cómo contribuir](docs/CONTRIBUTING.md)
- [README completo en inglés](README.md)

## Licencia

Home Radar se publica bajo la [licencia MIT](LICENSE). Las listas de bloqueo que se descargan al usarlo conservan sus propias licencias; mira [Listas de bloqueo y sus licencias](#listas-de-bloqueo-y-sus-licencias).
