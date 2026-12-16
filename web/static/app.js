(function () {
  "use strict";

  var MAX_HISTORIAL = 6;
  var TIMEOUT_MS = 130000; // un poco más que los 120 s del servidor

  var historial = document.getElementById("historial");
  var vacio = document.getElementById("vacio");
  var formulario = document.getElementById("formulario");
  var campo = document.getElementById("pregunta");
  var botonEnviar = document.getElementById("enviar");
  var botonNueva = document.getElementById("nueva");

  var mensajes = []; // [{role, content}] solo de intercambios exitosos
  var ocupado = false;

  function urlSegura(url) {
    try {
      var u = new URL(url); // solo URL absolutas
      return u.protocol === "https:" || u.protocol === "http:" ? u.href : null;
    } catch (e) {
      return null;
    }
  }

  function crearEnlace(texto, url) {
    var a = document.createElement("a");
    a.textContent = texto;
    a.href = url;
    a.target = "_blank";
    a.rel = "noopener noreferrer";
    return a;
  }

  // Formato mínimo (párrafos, listas, títulos, **negrita**, *cursiva*) construido con
  // nodos DOM y textContent: nunca se usa innerHTML con texto del modelo.
  function pintarInline(padre, texto, urls) {
    var re = /\*\*(.+?)\*\*|\*([^\s*][^*]*?)\*|\[([^\[\]\n]+)\](?!\()/g;
    var ultimo = 0;
    var m;
    while ((m = re.exec(texto)) !== null) {
      if (m[3] !== undefined && !urls[m[3].trim().toLowerCase()]) continue;
      padre.appendChild(document.createTextNode(texto.slice(ultimo, m.index)));
      if (m[1] !== undefined) {
        var b = document.createElement("strong");
        pintarInline(b, m[1], urls);
        padre.appendChild(b);
      } else if (m[2] !== undefined) {
        var i = document.createElement("em");
        pintarInline(i, m[2], urls);
        padre.appendChild(i);
      } else {
        padre.appendChild(crearEnlace(m[0], urls[m[3].trim().toLowerCase()]));
      }
      ultimo = m.index + m[0].length;
    }
    padre.appendChild(document.createTextNode(texto.slice(ultimo)));
  }

  function pintarTexto(contenedor, texto, fuentes) {
    var urls = {};
    (fuentes || []).forEach(function (f) {
      var u = f.url && urlSegura(f.url);
      if (u) urls[f.titulo.trim().toLowerCase()] = u;
    });

    var reLista = /^\s*([-*\u2022]|\d+[.)])\s+(.*)$/;
    var reTitulo = /^\s{0,3}#{1,6}\s+(.*)$/;
    var lista = null, parrafo = null;

    texto.split(/\r?\n/).forEach(function (linea) {
      var l = reLista.exec(linea);
      var t = reTitulo.exec(linea);
      if (l) {
        parrafo = null;
        var ordenada = /\d/.test(l[1]);
        if (!lista || lista.ordenada !== ordenada) {
          lista = { ordenada: ordenada, el: document.createElement(ordenada ? "ol" : "ul") };
          contenedor.appendChild(lista.el);
        }
        var li = document.createElement("li");
        pintarInline(li, l[2], urls);
        lista.el.appendChild(li);
      } else if (t) {
        lista = parrafo = null;
        var h = document.createElement("h4");
        pintarInline(h, t[1], urls);
        contenedor.appendChild(h);
      } else if (!linea.trim()) {
        lista = parrafo = null;
      } else {
        lista = null;
        if (!parrafo) {
          parrafo = document.createElement("p");
          contenedor.appendChild(parrafo);
        } else {
          parrafo.appendChild(document.createElement("br"));
        }
        pintarInline(parrafo, linea.trim(), urls);
      }
    });
  }

  function nuevoMensaje(clase) {
    if (vacio && vacio.parentNode) vacio.parentNode.removeChild(vacio);
    var div = document.createElement("div");
    div.className = "msg " + clase;
    historial.appendChild(div);
    return div;
  }

  function bajar() {
    historial.scrollTop = historial.scrollHeight;
  }

  function mostrarUsuario(texto) {
    var div = nuevoMensaje("usuario");
    var p = document.createElement("p");
    p.className = "texto";
    p.textContent = texto;
    div.appendChild(p);
    bajar();
  }

  function mostrarEspera() {
    var div = nuevoMensaje("cronista espera");
    div.setAttribute("role", "status");
    div.textContent = "El cronista está buscando en sus fuentes…";
    bajar();
    return div;
  }

  function mostrarError(texto) {
    var div = nuevoMensaje("cronista error");
    var p = document.createElement("p");
    p.className = "texto";
    p.textContent = texto;
    div.appendChild(p);
    bajar();
  }

  function mostrarRespuesta(d) {
    var div = nuevoMensaje("cronista");
    var p = document.createElement("div");
    p.className = "texto formato";
    pintarTexto(p, d.respuesta, d.fuentes);
    div.appendChild(p);

    var meta = document.createElement("p");
    meta.className = "meta";
    var seg = typeof d.segundos === "number" ? d.segundos.toLocaleString("es") + " s" : "";
    meta.textContent =
      "Herramienta: " + (d.herramienta || "ninguna") + (seg ? " · " + seg : "");
    div.appendChild(meta);

    if (d.fuentes && d.fuentes.length) {
      var t = document.createElement("p");
      t.className = "lista-fuentes-titulo";
      t.textContent = "Fuentes";
      div.appendChild(t);
      var ul = document.createElement("ul");
      ul.className = "lista-fuentes";
      d.fuentes.forEach(function (f) {
        var li = document.createElement("li");
        var u = f.url && urlSegura(f.url);
        if (u) li.appendChild(crearEnlace(f.titulo, u));
        else li.textContent = f.titulo;
        ul.appendChild(li);
      });
      div.appendChild(ul);
    }
    bajar();
  }

  function fijarOcupado(valor) {
    ocupado = valor;
    botonEnviar.disabled = valor;
    botonNueva.disabled = valor;
    document.querySelectorAll(".ejemplo, .preguntar-sitio").forEach(function (b) {
      b.disabled = valor;
    });
  }

  async function preguntar(texto) {
    texto = texto.trim();
    if (!texto || ocupado) return;

    fijarOcupado(true);
    mostrarUsuario(texto);
    campo.value = "";
    var espera = mostrarEspera();

    var envio = mensajes.concat([{ role: "user", content: texto }]).slice(-MAX_HISTORIAL);
    var control = new AbortController();
    var temporizador = setTimeout(function () { control.abort(); }, TIMEOUT_MS);

    try {
      var r = await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ mensajes: envio }),
        signal: control.signal,
      });
      var datos = await r.json().catch(function () { return {}; });
      espera.remove();
      if (!r.ok || !datos.respuesta) {
        mostrarError(datos.error || "No pude consultar al cronista en este momento. Intenta de nuevo más tarde.");
      } else {
        mensajes.push({ role: "user", content: texto });
        mensajes.push({ role: "assistant", content: datos.respuesta });
        mensajes = mensajes.slice(-MAX_HISTORIAL);
        mostrarRespuesta(datos);
      }
    } catch (e) {
      espera.remove();
      mostrarError(
        e && e.name === "AbortError"
          ? "El cronista está despertando; la primera pregunta puede tardar 1 o 2 minutos. Intenta de nuevo."
          : "No pude conectarme con el servidor. Revisa que esté en marcha e intenta de nuevo."
      );
    } finally {
      clearTimeout(temporizador);
      fijarOcupado(false);
      campo.focus();
    }
  }

  formulario.addEventListener("submit", function (ev) {
    ev.preventDefault();
    preguntar(campo.value);
  });

  document.querySelectorAll(".ejemplo").forEach(function (b) {
    b.addEventListener("click", function () { preguntar(b.textContent); });
  });

  document.querySelectorAll(".preguntar-sitio").forEach(function (b) {
    b.addEventListener("click", function () {
      document.getElementById("chat").scrollIntoView();
      preguntar(b.getAttribute("data-pregunta"));
    });
  });

  botonNueva.addEventListener("click", function () {
    mensajes = [];
    historial.textContent = "";
    var p = document.createElement("p");
    p.className = "vacio";
    p.id = "vacio";
    p.textContent = "Aún no hay mensajes. Escribe una pregunta o elige una de ejemplo.";
    historial.appendChild(p);
    vacio = p;
    campo.focus();
  });
})();
