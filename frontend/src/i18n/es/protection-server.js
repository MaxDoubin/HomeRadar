// Spanish for sentences the appliance writes on the Protection page: the headline, the
// self-test results and the DNS setup steps (backend/protection.py). The keys are the
// server's English sentences with the values it bakes in ({address}, {total}…) put back
// as placeholders; see lib/serverText.js. Keep them in step with backend/protection.py.
export default {
  // Headline under "Am I protected?"
  "Web filtering is turned off, so none of your devices are being protected by Home Radar.": "El filtrado web está desactivado, así que Home Radar no está protegiendo ninguno de tus dispositivos.",
  "Web filtering is switched on but isn't running right now, so your devices are not protected.": "El filtrado web está activado pero ahora mismo no está funcionando, así que tus dispositivos no están protegidos.",
  "No devices have been found on your network yet, so nothing is protected yet.": "Aún no se ha encontrado ningún dispositivo en tu red, así que todavía no hay nada protegido.",
  "All {total} of your devices are protected.": "Tus {total} dispositivos están protegidos.",
  "None of your {total} devices are using Home Radar's protection yet.": "Ninguno de tus {total} dispositivos usa todavía la protección de Home Radar.",
  "{covered} of your {total} devices are protected. The rest still need to be pointed at Home Radar.": "{covered} de tus {total} dispositivos están protegidos. Los demás todavía tienen que apuntar a Home Radar.",
  "Home Radar's address changed from {old} to {new}, so devices that still use the old one can't look up websites.": "La dirección de Home Radar cambió de {old} a {new}, así que los dispositivos que todavía usan la anterior no pueden consultar sitios web.",
  "This computer isn't connected to your home network right now, so it can't protect your devices. Check its cable or Wi-Fi.": "Esta computadora no está conectada a la red de tu casa en este momento, así que no puede proteger tus dispositivos. Revisa su cable o su Wi-Fi.",
  "Waiting for your devices to find the new address. This can take a few minutes.": "Esperando a que tus dispositivos encuentren la dirección nueva. Puede tardar unos minutos.",
  "None of your devices has asked Home Radar at its new address yet, so check your router's settings again.": "Ninguno de tus dispositivos ha consultado todavía a Home Radar en su dirección nueva, así que revisa otra vez la configuración de tu router.",

  // When the address can't be confirmed (backend/monitor/address_guard.py)
  "Home Radar runs inside a container here, so it can't see this computer's address.": "Aquí Home Radar funciona dentro de un contenedor, así que no puede ver la dirección de esta computadora.",
  "This computer isn't connected to your network right now. Connect it, then try again.": "Esta computadora no está conectada a tu red en este momento. Conéctala e inténtalo de nuevo.",
  "The address changed again. Reload this page and check it before you confirm.": "La dirección volvió a cambiar. Recarga esta página y revísala antes de confirmar.",

  // Self-test
  "Web filtering is turned off, so there is nothing to test. Turn it on first.": "El filtrado web está desactivado, así que no hay nada que probar. Actívalo primero.",
  "Filtering works: normal sites load and known bad sites are blocked.": "El filtrado funciona: los sitios normales cargan y los sitios peligrosos conocidos se bloquean.",
  "Home Radar's filter isn't answering as expected. Make sure it is running and listening.": "El filtro de Home Radar no responde como debería. Revisa que esté funcionando.",
  "Blocking looks fine, but normal websites didn't load through the filter.": "El bloqueo parece estar bien, pero los sitios web normales no cargaron a través del filtro.",
  "Normal websites load, but the blocking check didn't pass.": "Los sitios web normales cargan, pero la prueba de bloqueo no pasó.",
  "A normal website looked up fine.": "Un sitio web normal se consultó sin problemas.",
  "A normal website didn't resolve. Check the appliance's internet connection.": "No se pudo consultar un sitio web normal. Revisa la conexión a internet del equipo de Home Radar.",
  "There is no blocklist loaded yet, so blocking can't be tested. Update the blocklists first.": "Aún no hay ninguna lista de bloqueo cargada, así que no se puede probar el bloqueo. Actualiza primero las listas de bloqueo.",
  "A known bad website was blocked.": "Se bloqueó un sitio web peligroso conocido.",
  "That listed website doesn't seem to exist any more, so it proves nothing.": "Ese sitio de la lista parece que ya no existe, así que no demuestra nada.",
  "A known bad website was NOT blocked. It resolved normally.": "Un sitio web peligroso conocido NO se bloqueó. Se consultó con normalidad.",
  "No answer came back in time.": "No llegó ninguna respuesta a tiempo.",

  // Setup guide
  "this appliance's IP address": "la dirección IP del equipo de Home Radar",
  "Home Radar is listening for DNS on port {port}, not the standard port 53. Routers and phones can only send DNS to port 53, so they can't use it yet. Ask whoever set up the appliance to run it on port 53, or forward port 53 to port {port} on this machine.": "Home Radar está atendiendo las consultas DNS en el puerto {port}, no en el puerto estándar 53. Los routers y los teléfonos solo pueden enviar DNS al puerto 53, así que todavía no pueden usarlo. Pídele a quien instaló el equipo que lo ponga en el puerto 53, o que redirija el puerto 53 al puerto {port} de esta máquina.",
  "Open your router's settings page (often 192.168.0.1 or 192.168.1.1) and sign in.": "Abre la página de configuración de tu router (suele ser 192.168.0.1 o 192.168.1.1) e inicia sesión.",
  "Find the DNS settings. They are usually under Internet, WAN, LAN or DHCP.": "Busca la configuración de DNS. Suele estar en Internet, WAN, LAN o DHCP.",
  "Set the primary DNS server to {address}. Leave the second DNS box empty, because a second server lets devices skip Home Radar.": "Pon {address} como servidor DNS primario. Deja vacía la casilla del segundo DNS, porque un segundo servidor permite que los dispositivos se salten Home Radar.",
  "Save, then restart your devices (or turn Wi-Fi off and on) so they pick up the change.": "Guarda y luego reinicia tus dispositivos (o apaga y enciende el Wi-Fi) para que tomen el cambio.",
  "Come back to this page and run the self-test to confirm it works.": "Vuelve a esta página y haz la prueba de protección para confirmar que funciona.",
  "Open Settings, then Network & internet, then Wi-Fi (or Ethernet) and your network.": "Abre Configuración, luego Red e Internet, luego Wi-Fi (o Ethernet) y tu red.",
  "Next to DNS server assignment choose Edit, then Manual, and turn on IPv4.": "Junto a Asignación de servidor DNS elige Editar, luego Manual, y activa IPv4.",
  "Enter {address} as the Preferred DNS and save.": "Escribe {address} como DNS preferido y guarda.",
  "Open System Settings, then Network, and choose Wi-Fi (or Ethernet), then Details.": "Abre Ajustes del Sistema, luego Red, elige Wi-Fi (o Ethernet) y luego Detalles.",
  "Choose DNS and click the plus button.": "Elige DNS y haz clic en el botón con el signo más.",
  "Add {address}, remove other entries, and click OK.": "Agrega {address}, quita las demás entradas y haz clic en Aceptar.",
  "Open Settings, then Wi-Fi, and tap the (i) next to your network.": "Abre Configuración, luego Wi-Fi, y toca la (i) junto a tu red.",
  "Tap Configure DNS, choose Manual, and remove the existing servers.": "Toca Configurar DNS, elige Manual y quita los servidores que haya.",
  "Add {address} and tap Save.": "Agrega {address} y toca Guardar.",
  "Open Settings, then Network & internet, then Wi-Fi, and tap the gear next to your network.": "Abre Configuración, luego Red e Internet, luego Wi-Fi, y toca el engranaje junto a tu red.",
  "Tap Edit, then Advanced options, and change IP settings to Static.": "Toca Editar, luego Opciones avanzadas, y cambia Ajustes de IP a Estática.",
  "Enter {address} as DNS 1, leave DNS 2 empty, and save. Also turn off Private DNS in Settings if it is on.": "Escribe {address} como DNS 1, deja vacío DNS 2 y guarda. Además, desactiva DNS privado en Configuración si está activado.",
  "Open Settings, then Network, and select your Wi-Fi network.": "Abre Configuración, luego Red, y selecciona tu red Wi-Fi.",
  "Open Network, then Name servers, and choose Custom name servers.": "Abre Red, luego Servidores de nombres, y elige Servidores de nombres personalizados.",
  "Enter {address} as the first server and clear the others.": "Escribe {address} como primer servidor y borra los demás.",
  "Open the console's network settings and choose to set up the connection manually.": "Abre la configuración de red de la consola y elige configurar la conexión manualmente.",
  "Keep IP settings on Automatic and choose Manual for DNS.": "Deja los ajustes de IP en Automático y elige Manual para el DNS.",
  "Enter {address} as the primary DNS, leave the secondary blank or repeat the same address, and test the connection.": "Escribe {address} como DNS primario, deja el secundario en blanco o repite la misma dirección, y prueba la conexión.",

  // Undoing the setup (the rescue card)
  "In a web browser, type {router} and sign in. The password is often on a sticker on the router. If the page doesn't open, unplug the router, plug it back in and wait five minutes.": "En un navegador, escribe {router} e inicia sesión. La contraseña suele estar en una etiqueta del router. Si la página no se abre, desenchufa el router, vuelve a enchufarlo y espera cinco minutos.",
  "In a web browser, type your router's address and sign in. The address (often 192.168.0.1 or 192.168.1.1) and the password are usually on a sticker on the router. If the page doesn't open, unplug the router, plug it back in and wait five minutes.": "En un navegador, escribe la dirección de tu router e inicia sesión. La dirección (muchas veces 192.168.0.1 o 192.168.1.1) y la contraseña suelen estar en una etiqueta del router. Si la página no se abre, desenchufa el router, vuelve a enchufarlo y espera cinco minutos.",
  "Find the DNS settings, usually under Internet, WAN, LAN or DHCP, where {address} was typed in.": "Busca la configuración de DNS, que suele estar en Internet, WAN, LAN o DHCP, donde se escribió {address}.",
  "Put back the old DNS value written on this card. If there is none, choose Automatic or leave the boxes empty.": "Vuelve a poner el valor de DNS anterior anotado en esta tarjeta. Si no hay ninguno, elige Automático o deja las casillas vacías.",
  "Save, then turn Wi-Fi off and back on, on every device.": "Guarda y luego apaga y enciende el Wi-Fi en cada dispositivo.",
  "Next to DNS server assignment choose Edit, then Automatic (DHCP), and save.": "Junto a Asignación de servidor DNS elige Editar, luego Automático (DHCP), y guarda.",
  "Choose DNS, select {address}, click the minus button, and click OK.": "Elige DNS, selecciona {address}, haz clic en el botón con el signo menos y luego en Aceptar.",
  "Tap Configure DNS, choose Automatic and tap Save.": "Toca Configurar DNS, elige Automático y toca Guardar.",
  "Tap Edit, then Advanced options, change IP settings back to DHCP, and save.": "Toca Editar, luego Opciones avanzadas, vuelve a poner Ajustes de IP en DHCP y guarda.",
  "Open Network, then Name servers, and choose Automatic name servers.": "Abre Red, luego Servidores de nombres, y elige Servidores de nombres automáticos.",
  "Set DNS back to Automatic and test the connection.": "Vuelve a poner el DNS en Automático y prueba la conexión.",

  "Cox Panoramic and other ISP gateways that lock DNS": "Cox Panoramic y otros módems de proveedores que bloquean el DNS",
  "Gateways such as the Cox Panoramic Wifi gateway (common in Las Vegas) often don't let you change the DNS servers they hand out. Home Radar can't override that from here. You still have honest options:": "Los módems como el Cox Panoramic Wifi (común en Las Vegas) muchas veces no te dejan cambiar los servidores DNS que reparten. Home Radar no puede cambiar eso desde aquí. Aun así tienes opciones reales:",
  "Set the DNS by hand on each device (see the steps for Windows, Mac, phones and consoles). This works with any gateway, but you have to do it per device.": "Pon el DNS a mano en cada dispositivo (mira los pasos para Windows, Mac, teléfonos y consolas). Funciona con cualquier módem, pero hay que hacerlo dispositivo por dispositivo.",
  "Put the gateway into bridge mode (sometimes called IP passthrough) and use your own router, where you can set DNS. Cox support can help turn this on.": "Pon el módem en modo puente (a veces llamado IP passthrough) y usa tu propio router, donde sí puedes configurar el DNS. El soporte de Cox puede ayudarte a activarlo.",
  "Or plug your own router into the gateway and join your devices to the new router. This creates a double NAT (two routers), which is fine for most homes but can bother some games and hosting.": "O conecta tu propio router al módem y une tus dispositivos al router nuevo. Esto crea un doble NAT (dos routers), que va bien en la mayoría de las casas pero puede dar problemas con algunos juegos y servidores.",
  "If your router can hand out DNS through its own DHCP, point that setting at Home Radar. Home Radar does not currently run its own DHCP service, so it can't do this for you: the router has to.": "Si tu router puede repartir el DNS con su propio DHCP, apunta ese ajuste a Home Radar. Por ahora Home Radar no tiene su propio servicio DHCP, así que no puede hacerlo por ti: tiene que hacerlo el router.",
};
