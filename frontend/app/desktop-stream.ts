// A view owns one subscription across browser connectivity and page lifecycle changes.
type Hooks = {
  connecting: () => void;
  open: (socket: WebSocket) => void;
  online: () => void;
  frame: (payload: any, local: number) => void;
  heartbeat: (socket: WebSocket, local: number) => void;
  offline: () => void;
};

export function followDesktop(hooks: Hooks) {
  let current: WebSocket | undefined;
  let retry: number | undefined;
  let stopped = false;
  let attempt = 0;
  let last = 0;
  let first: number | undefined;

  function detach() {
    const prior = current;
    current = undefined;
    if (!prior) return;
    prior.onopen = prior.onmessage = prior.onclose = null;
    prior.close();
  }

  function lost() {
    detach();
    hooks.offline();
    // Spread tab retries. Keep foreground recovery short even during a release.
    const ceiling = document.hidden ? 15000 : 3200;
    const bound = Math.min(ceiling, 500 * 2 ** attempt);
    attempt = Math.min(5, attempt + 1);
    retry = window.setTimeout(start, bound * (0.8 + Math.random() * 0.2));
  }

  function start() {
    if (stopped || current) return;
    window.clearTimeout(retry);
    first = undefined;
    last = performance.now();
    hooks.connecting();
    const scheme = location.protocol === "https:" ? "wss://" : "ws://";
    let socket: WebSocket;
    try {
      current = socket = new WebSocket(scheme + location.host + "/ws");
    } catch {
      lost();
      return;
    }
    socket.onopen = () => {
      if (current === socket) hooks.open(socket);
    };
    socket.onmessage = (event) => {
      if (current !== socket) return;
      let payload;
      try {
        payload = JSON.parse(event.data);
      } catch {
        lost();
        return;
      }
      if (!payload || typeof payload !== "object" || Array.isArray(payload)) {
        lost();
        return;
      }
      last = performance.now();
      if (first === undefined) {
        first = last;
        hooks.online();
      } else if (last - first >= 2000) {
        // A server repeatedly dropping after a single frame must still back off.
        attempt = 0;
      }
      hooks.frame(payload, last);
    };
    socket.onclose = () => {
      if (current === socket) lost();
    };
  }

  function wake() {
    if (stopped || document.hidden) return;
    if (current) {
      if (
        current.readyState < WebSocket.CLOSING &&
        performance.now() - last < 5000
      )
        return;
      detach();
      hooks.offline();
    }
    start();
  }
  const watchdog = window.setInterval(() => {
    if (!current) return;
    const local = performance.now();
    if (local - last > (first === undefined ? 8000 : 12000)) {
      lost();
    } else if (current.readyState === WebSocket.OPEN && !document.hidden) {
      hooks.heartbeat(current, local);
    }
  }, 1000);
  window.addEventListener("online", wake);
  window.addEventListener("pageshow", wake);
  document.addEventListener("visibilitychange", wake);
  start();
  return () => {
    stopped = true;
    document.removeEventListener("visibilitychange", wake);
    window.removeEventListener("pageshow", wake);
    window.removeEventListener("online", wake);
    window.clearInterval(watchdog);
    window.clearTimeout(retry);
    detach();
  };
}
