(() => {
  const telegram = window.Telegram?.WebApp;
  const get = (id) => document.getElementById(id);
  const notice = get("notice");
  telegram?.ready();
  telegram?.expand();

  if (!telegram?.initData) {
    get("connection").textContent = "";
    notice.textContent = "Откройте голосование по кнопке в Telegram.";
    return;
  }

  const eventId = JSON.parse(get("event-id").textContent);
  const labels = { yes: "Да", no: "Нет", unclear: "Непонятно" };
  const voteButtons = [...get("choices").querySelectorAll("button")];
  const history = get("history");
  const chart = get("chart");
  const transcript = get("transcript-lines");
  const windowSize = 10;
  const columns = [];
  let snapshot;
  let asOf;
  let counts = new Map();
  let marks = new Map();
  let latestMark;
  let historySecond = null;
  let renderedSecond;
  let renderedPosition;
  let player;
  let playerReady = false;
  let playerDeadline;
  let showPlayerUnavailable;
  let latestRecordedVote = 0;
  let refreshing = false;
  let refreshRequested = false;
  let pendingVote = false;
  let socket;
  let retrySocketAt = 0;
  let socketReady = false;
  let refreshTimer;
  let lastSnapshotAt = -Infinity;
  let accessDenied = false;

  function formatTime(second) {
    return `${Math.floor(second / 60)}:${String(second % 60).padStart(2, "0")}`;
  }

  function elapsedSecond() {
    if (!snapshot?.starts_at) return 0;
    const now = Date.parse(snapshot.server_now) + performance.now() - asOf;
    const end = snapshot.ends_at ? Math.min(now, Date.parse(snapshot.ends_at)) : now;
    return Math.max(0, Math.floor((end - Date.parse(snapshot.starts_at)) / 1000));
  }

  function isRecording() {
    return Boolean(snapshot?.youtube_id && !snapshot.youtube_live);
  }

  let seekTarget = null;
  function videoPosition() {
    if (!playerReady) return undefined;
    let time;
    try {
      if (isRecording() && ![-1, 0, 1, 2, 5].includes(player.getPlayerState())) return undefined;
      time = player.getCurrentTime();
    } catch {
      showPlayerUnavailable(false);
      return undefined;
    }
    if (!Number.isFinite(time) || time < 0 || Math.floor(time) > 2147483647) return undefined;
    const second = Math.floor(time);
    if (seekTarget !== null) {
      if (second !== seekTarget) return undefined;
      seekTarget = null;
    }
    return second;
  }

  function showVideo(videoId) {
    const warning = get("video-warning");
    const frame = get("video-frame");
    get("video-link").href = `https://www.youtube.com/watch?v=${videoId}`;
    get("video").hidden = false;

    function unavailable(redraw = true) {
      if (!warning.hidden) return;
      clearTimeout(playerDeadline);
      playerReady = false;
      frame.replaceChildren();
      warning.hidden = false;
      warning.textContent = isRecording()
        ? "Встроенное видео недоступно. Для голосования по записи нужна позиция во встроенном плеере."
        : "Встроенное видео недоступно. Голосование продолжается по времени сервера.";
      if (redraw) draw(true);
    }
    showPlayerUnavailable = unavailable;

    function createPlayer() {
      if (!warning.hidden || !snapshot?.youtube_id) return;
      const embed = new URL(`https://www.youtube.com/embed/${videoId}`);
      embed.search = new URLSearchParams({ enablejsapi: "1", playsinline: "1", origin: window.location.origin });
      const iframe = document.createElement("iframe");
      iframe.id = "video-player";
      iframe.title = "Плеер YouTube";
      iframe.referrerPolicy = "strict-origin-when-cross-origin";
      iframe.allowFullscreen = true;
      iframe.src = embed.href;
      frame.append(iframe);
      try {
        player = new window.YT.Player(iframe, {
          events: {
            onReady() {
              if (!warning.hidden) return;
              clearTimeout(playerDeadline);
              playerReady = true;
              draw(true);
            },
            onStateChange() { draw(true); },
            onError: unavailable,
          },
        });
      } catch {
        unavailable();
      }
    }

    playerDeadline = setTimeout(unavailable, 10000);
    if (window.YT?.Player) {
      createPlayer();
    } else {
      window.onYouTubeIframeAPIReady = createPlayer;
      const script = document.createElement("script");
      script.src = "https://www.youtube.com/iframe_api";
      script.addEventListener("error", unavailable, { once: true });
      document.head.append(script);
    }
  }

  for (let i = 0; i < windowSize; i += 1) {
    const cell = document.createElement("li");
    const button = document.createElement("button");
    button.type = "button";
    const bars = document.createElement("span");
    bars.className = "bars";
    bars.setAttribute("aria-hidden", "true");
    const series = voteButtons.map(({ dataset: { choice } }) => {
      const bar = document.createElement("span");
      bar.className = `bar ${choice}`;
      const label = document.createElement("span");
      label.className = "bar-count";
      const fill = document.createElement("span");
      fill.className = "bar-fill";
      bar.append(label, fill);
      bars.append(bar);
      return { choice, label, fill };
    });
    const time = document.createElement("time");
    button.append(bars, time);
    button.addEventListener("click", () => browse(Number(button.dataset.second)));
    cell.append(button);
    chart.append(cell);
    columns.push({ button, time, series });
  }

  function drawChart(end) {
    const first = end - windowSize + 1;
    const max = Math.max(1, ...columns.flatMap((_, i) => Object.values(counts.get(first + i) || {})));
    for (const [i, { button, time, series }] of columns.entries()) {
      const second = first + i;
      const bucket = counts.get(second);
      const marked = marks.get(second);
      button.disabled = !snapshot?.starts_at || second < 0;
      button.style.visibility = button.disabled ? "hidden" : "";
      button.dataset.second = second;
      button.setAttribute("aria-pressed", String(second === historySecond));
      const label = second < 0 ? "" : formatTime(second);
      time.textContent = marked ? `${label} •` : label;
      time.dataset.short = second < 0 ? "" : String(second % 60).padStart(2, "0");
      button.toggleAttribute("data-marked", Boolean(marked));
      const parts = [label];
      for (const { choice, label: barLabel, fill } of series) {
        const total = bucket?.[choice] || 0;
        barLabel.textContent = total;
        fill.style.height = `${total / max * 80}%`;
        parts.push(`${labels[choice]} — ${total}`);
      }
      if (marked) parts.push(`Ваш голос — ${labels[marked]}`);
      button.setAttribute("aria-label", parts.join(", "));
    }
  }

  function drawTranscript(second) {
    const lines = snapshot?.transcript || [];
    const offset = snapshot?.recording_offset_seconds || 0;
    const recordingSecond = second - offset;
    get("transcript").hidden = !lines.length;
    if (!lines.length) return;
    const next = lines.findIndex((line) => line.start > recordingSecond);
    const current = next === -1 ? lines.length - 1 : next - 1;
    transcript.replaceChildren(...lines.slice(Math.max(0, current - 1), current + 3).map((line) => {
      const item = document.createElement("li");
      const time = document.createElement("time");
      const copy = document.createElement("span");
      const eventSecond = Math.floor(line.start + offset);
      time.textContent = eventSecond < 0 ? `−${formatTime(-eventSecond)}` : formatTime(eventSecond);
      copy.textContent = line.text;
      if (line.start <= recordingSecond && recordingSecond < line.end) item.setAttribute("aria-current", "true");
      item.append(time, copy);
      return item;
    }));
  }

  function draw(force = false) {
    if (snapshot?.recording_consent_required) return;
    const recording = isRecording();
    const position = recording ? videoPosition() : undefined;
    const second = recording ? position ?? latestRecordedVote : elapsedSecond();
    const duration = recording && playerReady ? player.getDuration() : 0;
    const durationSecond = Number.isFinite(duration) && duration > 0 ? Math.floor(duration) : 0;
    if (!force && second === renderedSecond && position === renderedPosition &&
        (!recording || history.max === String(durationSecond))) return;
    renderedSecond = second;
    renderedPosition = position;
    const latestSecond = recording ? Math.max(second, latestRecordedVote) : second;
    const end = historySecond === null ? second : Math.min(Math.max(windowSize - 1, historySecond), latestSecond);
    const selected = historySecond ?? second;
    const positionMissing = recording && position === undefined && historySecond === null;
    get("clock").textContent = positionMissing ? "—" : formatTime(selected);
    get("chart-title").textContent = historySecond === null ? "Последние 10 секунд" : "История голосов";
    const rangeEnd = recording ? durationSecond : latestSecond;
    const rangePosition = recording ? seekTarget ?? position ?? 0 : selected;
    history.max = String(rangeEnd);
    history.value = String(rangePosition);
    history.setAttribute("aria-valuetext", get("clock").textContent);
    history.disabled = rangeEnd === 0;
    get("earlier").disabled = history.disabled || rangePosition === 0;
    get("later").disabled = history.disabled || rangePosition >= rangeEnd;
    get("live").disabled = historySecond === null;
    for (const button of voteButtons) button.disabled = !canVote(position);
    const markedSecond = historySecond ?? (recording ? position : latestMark);
    const mark = marks.get(markedSecond);
    get("mark").hidden = !mark;
    get("mark-label").textContent = mark ? `${formatTime(markedSecond)} · ${labels[mark]}` : "";
    get("cancel").dataset.second = markedSecond;
    get("cancel").disabled = !mark || pendingVote || accessDenied || (recording && snapshot?.status === "closed");
    get("host").hidden = !snapshot?.is_host;
    get("start").hidden = recording || snapshot?.status !== "pending";
    get("close").hidden = recording || snapshot?.status !== "live";
    get("import").hidden = !recording && snapshot?.status !== "closed";
    get("recording-consent-toggle").hidden = !recording;
    get("recording-consent-toggle").disabled = pendingVote || accessDenied;
    get("recording-consent-toggle").textContent = snapshot?.recording_display_consent
      ? "Отозвать согласие на показ" : "Разрешить показ профиля";
    if (recording) {
      const video = get("video");
      const actions = get("choices").closest(".actions");
      if (video.nextElementSibling !== actions) video.after(actions, get("vote-status"));
    }
    for (const id of ["start", "close", "upload"]) get(id).disabled = pendingVote || accessDenied;
    drawChart(positionMissing && !counts.size ? -1 : end);
    const bucket = counts.get(selected);
    get("chart-detail").textContent = (recording || snapshot?.starts_at) && (!positionMissing || counts.size)
      ? `${formatTime(selected)} · ${Object.entries(labels).map(([choice, label]) => `${label} ${bucket?.[choice] || 0}`).join(" · ")}`
      : "";
    if (positionMissing) get("transcript").hidden = true;
    else drawTranscript(selected);
  }

  function browse(second) {
    const target = Math.max(0, Math.min(second, Number(history.max)));
    if (isRecording()) {
      if (!playerReady || history.disabled) return;
      seekTarget = target;
      try {
        player.seekTo(target, true);
      } catch {
        seekTarget = null;
        showPlayerUnavailable(false);
      }
    } else {
      historySecond = target;
    }
    draw(true);
  }

  history.addEventListener("input", () => browse(Number(history.value)));
  get("earlier").addEventListener("click", () => browse(Number(history.value) - windowSize));
  get("later").addEventListener("click", () => browse(Number(history.value) + windowSize));
  get("live").addEventListener("click", () => {
    historySecond = null;
    draw(true);
  });

  async function request(path, options = {}) {
    const response = await fetch(path, {
      ...options,
      cache: "no-store",
      mode: "same-origin",
      redirect: "error",
      signal: AbortSignal.timeout?.(8000),
      headers: { "X-Telegram-Init-Data": telegram.initData, ...options.headers },
    });
    if (!response.ok) {
      const error = new Error("Vote request failed");
      error.status = response.status;
      throw error;
    }
    return response;
  }

  let recordingConsentPrompted = false;
  function setSnapshot(data, receivedAt) {
    if (snapshot && (
      data.revision < snapshot.revision
      || (data.revision === snapshot.revision && Date.parse(data.server_now) < Date.parse(snapshot.server_now))
    )) return;
    lastSnapshotAt = performance.now();
    if (!snapshot) window.liveVoteParticipants?.initialize(query => request("participants/" + query));
    if ((data.recording_consent_required || snapshot?.recording_consent_required) && receivedAt < asOf) return;
    get("panel").hidden = !!data.recording_consent_required;
    get("recording-consent-entry").hidden = !data.recording_consent_required;
    if (data.recording_consent_required) {
      if (snapshot?.youtube_id) {
        playerReady = false;
        seekTarget = null;
        clearTimeout(playerDeadline);
        player?.destroy?.();
        player = null;
        get("video-frame").replaceChildren();
      }
      snapshot = data;
      asOf = receivedAt;
      window.liveVoteParticipants?.setAvailable(false);
      if (!recordingConsentPrompted) {
        recordingConsentPrompted = true;
        get("recording-consent").showModal();
      }
      return;
    }
    const showPlayer = data.youtube_id && !snapshot?.youtube_id;
    snapshot = data;
    asOf = receivedAt;
    if (get("recording-consent").open) get("recording-consent").close();
    window.liveVoteParticipants?.setAvailable(isRecording() && snapshot.recording_display_consent === true);
    window.liveVoteParticipants?.refresh();
    if (isRecording()) voteNoticeAccepted = true;
    counts = new Map(data.counts.map(({ second, yes, no, unclear }) => [second, { yes, no, unclear }]));
    marks = new Map(data.marks.map(({ second, choice }) => [second, choice]));
    latestMark = data.marks.reduce((latest, mark) => Math.max(latest, mark.second), -1);
    if (isRecording()) {
      latestRecordedVote = data.counts.reduce((latest, bucket) => Math.max(latest, bucket.second), Math.max(0, latestMark));
    }
    if (showPlayer) {
      if (isRecording()) {
        get("live").textContent = "К видео";
        get("vote-notice-time").textContent = "Голос сохраняется на секунде записи, выбранной при нажатии кнопки голосования.";
      } else {
        get("vote-notice-time").append(" Позиция видео также сохраняется, если плеер её сообщает.");
      }
      showVideo(data.youtube_id);
    }
    notice.textContent = data.status === "closed" ? "Голосование завершено."
      : isRecording() || data.status === "live" ? "" : "Ожидаем начала голосования.";
    draw(true);
  }

  async function refresh() {
    if (accessDenied) return;
    refreshRequested = true;
    if (refreshing) return;
    refreshing = true;
    try {
      while (refreshRequested) {
        refreshRequested = false;
        const startedAt = performance.now();
        const response = await request("snapshot/");
        const data = await response.json();
        const receivedAt = performance.now();
        setSnapshot(data, (startedAt + receivedAt) / 2);
        get("connection").textContent = socketReady ? "Подключено" : "Обновляем данные";
      }
    } catch (error) {
      accessDenied = [401, 403, 404].includes(error.status);
      get("connection").textContent = accessDenied ? "" : "Восстанавливаем связь…";
      if (accessDenied) {
        socket?.close();
        notice.textContent = "Голосование недоступно. Откройте его заново из Telegram.";
        draw(true);
      }
    } finally {
      refreshing = false;
    }
  }

  async function changeEvent(path, options, feedback) {
    if (pendingVote || accessDenied || !snapshot) return;
    pendingVote = true;
    const status = get("vote-status");
    status.textContent = "Отправляем…";
    draw(true);
    try {
      const startedAt = performance.now();
      const response = await request(path, options);
      setSnapshot(await response.json(), (startedAt + performance.now()) / 2);
      status.textContent = feedback;
    } catch (error) {
      status.textContent = error.status === 409
        ? "Голосование сейчас недоступно."
        : "Не удалось подтвердить действие. Проверьте, сохранились ли изменения.";
    } finally {
      pendingVote = false;
      draw(true);
      refresh();
    }
  }

  const voteNotice = get("vote-notice");
  let voteNoticeAccepted = false;
  let choiceToConfirm = null;

  function canVote(position) {
    if (pendingVote || accessDenied || !snapshot) return false;
    if (!isRecording()) return snapshot.status === "live";
    return snapshot.status !== "closed" && snapshot.recording_display_consent && position !== undefined;
  }

  function setRecordingConsent(consent) {
    changeEvent("recording-consent/", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ consent }),
    }, consent ? "Согласие сохранено." : "Согласие отозвано.");
  }

  get("recording-consent-confirm").addEventListener("click", () => {
    get("recording-consent").close();
    setRecordingConsent(true);
  });
  get("recording-consent-cancel").addEventListener("click", () => get("recording-consent").close());
  get("recording-consent-open").addEventListener("click", () => get("recording-consent").showModal());
  get("recording-consent-toggle").addEventListener("click", () => {
    if (snapshot?.recording_display_consent) setRecordingConsent(false);
    else get("recording-consent").showModal();
  });

  function castVote(choice, position_seconds) {
    changeEvent("votes/", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ choice, position_seconds }),
    }, "Голос принят.");
  }

  for (const button of voteButtons) {
    button.addEventListener("click", () => {
      const position = videoPosition();
      if (!canVote(position) || voteNotice.open) return;
      const { choice } = button.dataset;
      if (voteNoticeAccepted) {
        castVote(choice, position);
      } else {
        choiceToConfirm = { choice, position };
        const time = isRecording() ? ` · ${formatTime(position)}` : "";
        get("vote-notice-choice").textContent = `Ваш выбор — «${labels[choice]}»${time}.`;
        voteNotice.showModal();
      }
    });
  }

  get("vote-notice-cancel").addEventListener("click", () => voteNotice.close());
  voteNotice.addEventListener("close", () => {
    if (!voteNotice.open) choiceToConfirm = null;
  });
  get("vote-notice-confirm").addEventListener("click", () => {
    if (!voteNotice.open) return;
    const { choice, position } = choiceToConfirm;
    voteNotice.close();
    const currentPosition = videoPosition();
    if (!canVote(currentPosition)) {
      get("vote-status").textContent = "Голосование сейчас недоступно.";
      return;
    }
    voteNoticeAccepted = true;
    castVote(choice, isRecording() ? position : currentPosition);
  });

  get("cancel").addEventListener("click", (event) => {
    changeEvent(`votes/${Number(event.currentTarget.dataset.second)}/`, { method: "DELETE" }, "Голос отменён.");
  });

  get("share")?.addEventListener("click", (event) => {
    telegram.openTelegramLink(event.currentTarget.value);
  });

  get("start").addEventListener("click", () => {
    changeEvent("start/", { method: "POST" }, "Голосование началось.");
  });
  get("close").addEventListener("click", () => {
    if (window.confirm("Завершить голосование?")) {
      changeEvent("close/", { method: "POST" }, "Голосование завершено.");
    }
  });
  get("import").addEventListener("submit", async (event) => {
    event.preventDefault();
    const file = get("transcript-file").files[0];
    if (!file) return;
    let segments;
    try {
      const data = JSON.parse(await file.text());
      segments = Array.isArray(data) ? data : data.segments;
      if (!Array.isArray(segments)) throw new Error("Segments must be an array");
    } catch {
      get("vote-status").textContent = "Выберите JSON-файл с сегментами расшифровки.";
      return;
    }
    changeEvent("transcript/", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ recording_offset_seconds: get("offset").valueAsNumber, segments }),
    }, "Расшифровка сохранена.");
  });

  function connect() {
    if (document.hidden || accessDenied || !snapshot || snapshot.recording_consent_required ||
        isRecording() || socket || performance.now() < retrySocketAt) return;
    const url = new URL("/api/group/map/live/", window.location.origin);
    url.protocol = url.protocol === "https:" ? "wss:" : "ws:";
    const connection = new WebSocket(url);
    socket = connection;
    const deadline = setTimeout(() => connection.close(), 5000);
    connection.addEventListener("open", () => {
      connection.send(JSON.stringify({
        type: "video_vote",
        event_id: eventId,
        init_data: telegram.initData,
        revision: snapshot.revision,
      }));
    });
    connection.addEventListener("message", (event) => {
      let data;
      try {
        data = JSON.parse(event.data);
      } catch {
        return;
      }
      if (data.type !== "video_vote_changed") return;
      clearTimeout(deadline);
      socketReady = true;
      get("connection").textContent = "Подключено";
      if (data.revision > snapshot.revision && !refreshTimer) {
        refreshTimer = setTimeout(() => {
          refreshTimer = null;
          if (!document.hidden) refresh();
        }, 200);
      }
    });
    connection.addEventListener("close", () => {
      clearTimeout(deadline);
      socket = null;
      socketReady = false;
      retrySocketAt = performance.now() + 3000;
      if (!accessDenied && !document.hidden) {
        get("connection").textContent = "Переподключаемся…";
        refresh();
      }
    });
  }

  setInterval(() => {
    if (document.hidden || accessDenied) return;
    draw();
    connect();
    const pollInterval = socketReady ? 15000 : 1500;
    if (performance.now() - lastSnapshotAt > pollInterval && !refreshing) refresh();
  }, 250);
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) {
      socket?.close();
    } else {
      retrySocketAt = 0;
      refresh();
      connect();
    }
  });
  refresh();
})();
