# Conoce Home Radar en cinco minutos

[In English](../EVALUATOR_QUICKSTART.md)

Para jueces, docentes y evaluadores. Necesitas una computadora, no una red donde probar.

## Ábrelo

Necesitas Python 3.11 o más nuevo y, la primera vez, [Node.js](https://nodejs.org/es/download)
20 o más nuevo para armar el panel.

```bash
git clone https://github.com/MaxDoubin/HomeRadar.git
cd HomeRadar
python3 scripts/demo.py
```

(En Windows: `python scripts/demo.py`.) La primera vez instala lo que necesita dentro de la
carpeta del proyecto y puede tardar unos minutos; ábrelo antes de que llegue tu público.
Después tarda segundos. El navegador se abre en una casa de mentira con cinco dispositivos.

Este es el programa de verdad, no una maqueta. La casa que muestra es simulada, y una línea
arriba de cada página lo dice. Solo esta computadora puede abrir la página. Tu propia red no se
toca: no hay escaneo ni preguntas a tu router. De internet, la demostración baja las listas
públicas de bloqueo y la lista del gobierno de Estados Unidos con fallas de seguridad conocidas,
y comprueba que la conexión funciona. **Ctrl+C** en la terminal borra todo lo que guardó.

Puedes abrirlo mucho antes de presentar. La familia de mentira sigue usando el internet
mientras tanto, así que una hora después los números siguen siendo de hoy.

![Página de inicio de la casa de demostración: calificación A con 94 de 100 puntos, 4 de 5 dispositivos protegidos, 3 amenazas detenidas hoy y una lista de pasos que subirían la calificación.](../images/home-es-light.webp)

## Cinco minutos de clics

| | Haz esto | Qué demuestra |
|---|---|---|
| **1** | Quédate en **Inicio**. Baja hasta la calificación si no está arriba. Léela, y también "Cómo subir tu calificación". | Una familia recibe una sola letra y los pasos exactos, con puntos, para mejorarla. |
| **2** | Abre **Dispositivos** y luego **Kids' tablet**. Lee "Por qué esta puntuación de confianza". | Todas las puntuaciones empiezan en 100, y cada punto perdido tiene un motivo y un siguiente paso. [Las reglas están por escrito](../TRUST_SCORE.md) (en inglés). |
| **3** | Abre **Protección**. En "Revisar un sitio web" prueba `doubleclick.net` y luego `wikipedia.org`. | Uno se bloquea y el otro no, con el motivo en palabras sencillas. La respuesta viene del mismo código que decide las búsquedas reales. |
| **4** | Abre **Familia**. En la tarjeta de Leo elige **Pausar internet** y luego **1 hora**. Vuelve a **Protección**, elige "Kids' tablet" en "Revisar para" y revisa `khanacademy.org`. | Una regla para una persona llega de una vez a todos sus dispositivos. |
| **5** | Quédate en **Protección**. En "Qué bloquear" enciende **Redes sociales**. En la misma página toca **Probar mi protección**. | La prueba es real: Home Radar le pregunta a su propio servidor DNS por un sitio normal y por uno de una lista de bloqueo descargada, y comprueba las dos respuestas. |
| **6** | Abre **Configuración**, luego **Modo de presentación**, y toca **Reproducir historia de demostración**. Mira el Mapa en vivo y después abre **Alertas**. | Se une un dispositivo desconocido, intenta abrir un sitio web peligroso y luego empieza un ataque Wi-Fi. El ataque es inventado y dice que es simulado. Las alertas, las puntuaciones y las explicaciones las produce el código normal. |
| **7** | Abre **Protección** y luego la pestaña **Privacidad**. Mira "¿Quién te rastrea?" y luego "Conexiones externas". | Con qué empresas hablan los dispositivos, y todos los servicios externos que usa el propio Home Radar, con la forma de apagar cada uno. |
| **8** | Al final del menú lateral elige **Oscuro** y luego **Español** o **English**. Haz la ventana tan angosta como un teléfono. | Los menús, los botones y las explicaciones están traducidos y funcionan en un teléfono. Los nombres que escribe la familia quedan como los escribió. |

Si el paso 5 dice que todavía no hay ninguna lista de bloqueo, espera medio minuto y prueba de
nuevo: la demostración baja las listas públicas al empezar. Sin internet ese paso no puede
salir bien, y la página lo dice.

**Para una clase que conoce la terminal:** mientras la demostración está abierta, pregúntale
directamente a su servidor DNS, como lo haría un teléfono. El primer nombre no existe, dice
Home Radar; el segundo recibe su dirección. (`dig` está en el paquete `dnsutils`. Si el puerto
está ocupado, la demostración usa otro; la página Protección lo muestra.)

```bash
dig -p 5354 @127.0.0.1 doubleclick.net
dig -p 5354 @127.0.0.1 wikipedia.org
```

## Otras formas de abrirlo

- **Docker.** Un solo comando, pero quien visita solo puede mirar: pausar, cambiar y probar la
  protección están desactivados, y no hay servidor DNS, así que los pasos 3 a 5 no aplican. El
  comando está en el [README](../../README.es.md#pruébalo-con-una-casa-de-mentira).
- **Un enlace público.** [`render.yaml`](../../render.yaml) pone la misma demostración de solo
  mirar en el plan gratuito de Render, con tu propia cuenta. Se duerme cuando nadie la usa, así
  que ábrela un minuto antes de presentar.
- **Tu propia casa.** Las apps de escritorio de la
  [página de descargas](https://github.com/MaxDoubin/HomeRadar/releases/tag/latest) miran tu
  red real y no traen una casa de mentira. No están firmadas; el
  [README](../../README.md#first-launch-notes) (en inglés) dice qué te va a preguntar tu
  computadora.

## Qué es real y qué es simulado

| Real, el mismo código que en una casa | Simulado, solo en la demostración |
|---|---|
| El panel, las puntuaciones, la calificación, las alertas y sus explicaciones | Los cinco dispositivos, las tres personas y un día de sus búsquedas de sitios |
| El servidor DNS, las listas de bloqueo, "Revisar un sitio web" y "Probar mi protección" | Los ataques. Nadie está atacando y no se envía tráfico de ataque |
| Las reglas de la familia, las pausas, las horas de dormir, la página de privacidad, el historial, descargarlo y borrarlo | Un corte de internet y el historial de la salud del internet |
| Las conexiones externas: las listas públicas se descargan de verdad, y la revisión del internet le pregunta al internet de verdad | Un fragmento del catálogo de vulnerabilidades del gobierno de Estados Unidos, hasta que se descarga el real |

El modo demostración deja entrar sin código de vinculación. Viene apagado y nunca debe usarse
en una casa real.

## Lo que esto no muestra

Límites, con honestidad, para que nadie tenga que descubrirlos preguntando:

- Una demostración no puede mostrar cómo se descubren los dispositivos, porque no toca tu red.
  El código está en `backend/discovery/`, y
  [Identificación de dispositivos](../DEVICE_FINGERPRINTING.md) lo explica (en inglés).
- El bloqueo funciona con los dispositivos que usan Home Radar para buscar los sitios. Un
  teléfono con datos móviles o una VPN queda fuera de su alcance.
- Qué se ha probado y qué no (una semana en una casa real, por ejemplo) está en el
  [resumen de resultados](../overhaul/RESULTS.md) (en inglés) y en el
  [estado del proyecto](../../README.es.md#estado-del-proyecto).

## Mira por dentro

- [Recorrido por el código](RECORRIDO_CODIGO.md): diez paradas, cada una con un ejercicio corto.
- [Arquitectura](../ARCHITECTURE.md) y [política de seguridad](../../SECURITY.md) (en inglés).
- Corre las pruebas tú mismo:

  ```bash
  python3 -m venv .venv
  .venv/bin/pip install -r backend/requirements-dev.txt
  .venv/bin/python -m pytest tests/
  cd frontend && npm ci && npm test
  ```

  Cada cambio también las corre en GitHub; la insignia al inicio del
  [README](../../README.md) lleva a los resultados.
