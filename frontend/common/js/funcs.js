(function () {
  'use strict';

  window.DOCUMENT_URL = new URL(window.location.href);

  window.get_root_domain = function get_root_domain() {
    var parts = window.location.hostname.split('.');
    return parts.length > 2 ? parts.slice(-2).join('.') : window.location.hostname;
  };

  window.get_parm = function get_parm(name) {
    return new URLSearchParams(window.location.search).get(name) || '';
  };

  window.url_path = function url_path() {
    return window.location.origin + window.location.pathname;
  };

  window.get_api_url = function get_api_url() {
    if (window.location.origin === 'https://2.27.167.172') return window.location.origin;
    return window.DOVERABOT_API_URL || 'https://api.doverabot.ru';
  };

  function write_auth_cookie(raw) {
    var cookie = 'auth_data=' + encodeURIComponent(raw) + '; Max-Age=2592000; Path=/; SameSite=Lax';
    if (window.location.protocol === 'https:') cookie += '; Secure';
    if (window.location.hostname === 'doverabot.ru' || window.location.hostname.endsWith('.doverabot.ru')) {
      cookie += '; Domain=.doverabot.ru';
    }
    document.cookie = cookie;
  }

  function store_auth_data(authData) {
    var raw = JSON.stringify(authData);
    try {
      window.localStorage.setItem('auth_data', raw);
      window.localStorage.setItem('doverabot_auth', raw);
    } catch (e) {
      // localStorage can be unavailable in restricted browser contexts.
    }
    try {
      write_auth_cookie(raw);
    } catch (e) {
      // Cookie storage is a compatibility path; auth still works from localStorage.
    }
    return raw;
  }

  function get_auth_cookie_raw() {
    var matches = document.cookie.match(new RegExp('(?:^|; )auth_data=([^;]*)'));
    return matches ? decodeURIComponent(matches[1]) : '';
  }

  function get_stored_auth_raw() {
    try {
      var localRaw = window.localStorage.getItem('auth_data') ||
        window.localStorage.getItem('doverabot_auth');
      if (localRaw) return localRaw;
    } catch (e) {
      // Continue to sessionStorage/cookie fallback.
    }
    try {
      var sessionRaw = window.sessionStorage.getItem('auth_data') ||
        window.sessionStorage.getItem('doverabot_auth');
      if (sessionRaw) return sessionRaw;
    } catch (e) {
      // Continue to cookie fallback.
    }
    return get_auth_cookie_raw();
  }

  var telegram_web_app_promise = null;
  function set_telegram_web_app_auth_error(code) {
    window.telegram_web_app_auth_error = code;
  }

  function telegram_web_app() {
    var params = new URLSearchParams(window.location.search);
    var is_mini_app = params.get('mini_app') === '1';
    var has_start_param = params.has('tgWebAppStartParam') || params.has('startapp');
    if (!is_mini_app && !has_start_param && !(window.Telegram && window.Telegram.WebApp)) {
      return Promise.resolve(null);
    }
    if (window.Telegram && window.Telegram.WebApp) {
      return Promise.resolve(window.Telegram.WebApp);
    }
    if (telegram_web_app_promise) return telegram_web_app_promise;
    telegram_web_app_promise = new Promise(function (resolve) {
      var script = document.createElement('script');
      script.src = 'https://telegram.org/js/telegram-web-app.js';
      script.onload = function () { resolve(window.Telegram && window.Telegram.WebApp); };
      script.onerror = function () { resolve(null); };
      document.head.appendChild(script);
    });
    return telegram_web_app_promise;
  }

  function route_main_mini_app_start_param(webApp) {
    var params = new URLSearchParams(window.location.search);
    if (window.location.pathname === '/' && params.get('public_map') === '1') return false;
    var startParam = params.get('tgWebAppStartParam') || params.get('startapp') || '';
    if (!startParam && webApp && webApp.initDataUnsafe) {
      startParam = webApp.initDataUnsafe.start_param || '';
    }
    var match = /^([mg])_(-?\d{1,20})$/.exec(startParam);
    var groupCard = /^p_[1-9]\d{0,18}(?:_[a-f0-9]{32})?$/.test(startParam);
    var eveningEvent = /^e_(m[A-Za-z0-9_-]{8})(?:_([a-f0-9]{64}))?$/.exec(startParam);
    var offerMap = window.location.pathname === '/offer/';
    var participantMapLaunch = offerMap && params.get('participant_map') === '1' && params.get('mini_app') === '1';
    if (eveningEvent || (participantMapLaunch && /^m[A-Za-z0-9_-]{8}$/.test(params.get('evening_event') || ''))) {
      auth_launch_source = 'ссылка на ивент';
    } else if (groupCard || match || (offerMap && (params.get('group_card') === '1' ||
        /^-?\d{1,20}$/.test(params.get('chat_id') || ''))) ||
        (window.location.pathname === '/graph/' && /^-?\d{1,20}$/.test(params.get('tgr') || ''))) {
      auth_launch_source = 'группа';
    } else if (!startParam && participantMapLaunch && !params.has('chat_id') && !params.has('evening_event')) {
      auth_launch_source = 'личная карта';
    }
    if (!match && !groupCard && !eveningEvent) {
      if (startParam || window.location.pathname !== '/' || !webApp || !webApp.initData) return false;
      var root = typeof document !== 'undefined' && document.documentElement;
      if (!root || !root.dataset || root.dataset.participantMapRoot !== '1') return false;
      var participantMap = new URL('/offer/', window.location.origin);
      participantMap.searchParams.set('participant_map', '1');
      participantMap.searchParams.set('mini_app', '1');
      if (params.get('keep_user_data') === 'on') participantMap.searchParams.set('keep_user_data', 'on');
      participantMap.hash = window.location.hash;
      window.location.replace(participantMap.toString());
      return true;
    }
    var domainHost = /(^|\.)doverabot\.ru$/i.test(window.location.hostname);
    var isMap = Boolean(eveningEvent) || groupCard || (match && match[1] === 'm');
    var routeKey = eveningEvent ? 'participant_map' : groupCard ? 'group_card' : (isMap ? 'chat_id' : 'tgr');
    var routeValue = eveningEvent ? '1' : groupCard ? '1' : match[2];
    var target = new URL(isMap
      ? (domainHost ? 'https://doverabot.ru/offer/' : '/offer/')
      : (domainHost ? 'https://doverabot.ru/graph/' : '/graph/'), window.location.origin);
    if (window.location.origin === target.origin && window.location.pathname === target.pathname &&
        params.get(routeKey) === routeValue && (!eveningEvent || (params.get('evening_event') === eveningEvent[1] &&
          params.get('share_token') === (eveningEvent[2] || null)))) return false;
    target.searchParams.set(routeKey, routeValue);
    if (eveningEvent) target.searchParams.set('evening_event', eveningEvent[1]);
    if (eveningEvent && eveningEvent[2]) target.searchParams.set('share_token', eveningEvent[2]);
    target.searchParams.set('mini_app', '1');
    target.hash = window.location.hash;
    if (eveningEvent && webApp && webApp.initData) {
      var fragment = new URLSearchParams(target.hash.slice(1));
      if (!fragment.get('tgWebAppData')) {
        fragment.set('tgWebAppData', webApp.initData);
        target.hash = fragment.toString();
      }
    }
    window.location.replace(target.toString());
    return true;
  }

  var telegram_auth_stage = 'sdk';
  var auth_started = Date.now(), auth_request_at = null, auth_response_at = null;
  var auth_url = '', auth_status = null, auth_result = 'pending';
  var auth_launch_source = null;
  var auth_script_src = document.currentScript && document.currentScript.src;
  var auth_script_url = auth_script_src && new URL(auth_script_src, window.location.origin);
  var auth_release = auth_script_url && auth_script_url.pathname === '/common/js/funcs.js' &&
    /^(?:[0-9a-f]{12}|[0-9a-f]{40})$/.exec(auth_script_url.searchParams.get('v') || '');
  var authdata_token_pending = false;
  var auth_content_type = null;
  var auth_body_kind = null;
  var auth_request_id = null;

  async function authenticate_telegram_web_app() {
    var webApp = await telegram_web_app();
    if (!webApp) {
      set_telegram_web_app_auth_error('sdk_unavailable');
      return null;
    }
    if (route_main_mini_app_start_param(webApp)) {
      set_telegram_web_app_auth_error('redirected');
      return null;
    }
    if (webApp.ready) webApp.ready();
    if (webApp.expand) webApp.expand();
    if (webApp.disableVerticalSwipes) webApp.disableVerticalSwipes();
    if (!webApp.initData) {
      set_telegram_web_app_auth_error('init_data_missing');
      return null;
    }
    try {
      var authUrl = window.location.hostname === 'doverabot.ru' || window.location.hostname === 'map.doverabot.ru'
        ? new URL('/auth/telegram/', window.location.origin)
        : new URL('/api/auth/telegram/', window.get_api_url());
      telegram_auth_stage = 'request';
      auth_url = authUrl.origin + authUrl.pathname;
      auth_request_at = Date.now();
      var authOptions = {
        method: 'POST',
        headers: { 'Content-Type': 'application/x-www-form-urlencoded;charset=UTF-8' },
        body: 'init_data=' + encodeURIComponent(webApp.initData),
        credentials: 'omit'
      };
      var launchHash = new URLSearchParams(webApp.initData).get('hash');
      var canReconnect = authUrl.origin === window.location.origin && /^[a-f0-9]{64}$/.test(launchHash);
      var response = await fetch(authUrl.toString(), authOptions);
      auth_response_at = Date.now();
      auth_status = Number(response.status) || null;
      auth_result = 'response';
      var contentType = response.headers && response.headers.get('Content-Type');
      if (contentType) {
        var mime = contentType.split(';', 1)[0].trim().toLowerCase();
        auth_content_type = /^(application\/(?:json|problem\+json|octet-stream)|text\/(?:html|plain|json))$/.test(mime)
          ? mime : 'other';
      }
      if (!response.ok) {
        var status = Number(response.status);
        var errorCode = status >= 100 && status <= 599 ? 'auth_http_' + status : 'auth_http_error';
        if (status === 400) {
          try {
            auth_body_kind = 'unreadable';
            var body = await response.text();
            auth_body_kind = !body.trim() ? 'empty'
              : auth_content_type === 'text/html' || /^\s*<(?:!doctype\s+html\b|html\b)/i.test(body)
                ? 'html' : 'invalid-or-non-json';
            var error = JSON.parse(body);
            if (error && [
              'auth_invalid', 'auth_hash_invalid', 'auth_expired', 'auth_pending_profile', 'auth_configuration',
              'auth_parse_error', 'auth_validation_error', 'auth_rejected'
            ].includes(error.code)) {
              if (typeof error.request_id === 'string' && /^[a-f0-9]{32}$/.test(error.request_id)) {
                auth_request_id = error.request_id;
              }
              errorCode = error.code;
              auth_body_kind = 'json-auth-code';
            } else if (error && typeof error.message === 'string') {
              if (error.message === 'Неверный запрос') errorCode = 'auth_invalid';
              else if (error.message === 'Неверный запрос, данные не прошли проверку на hash') errorCode = 'auth_hash_invalid';
              else if (error.message === 'Неверный запрос, данные авторизации устарели') errorCode = 'auth_expired';
              else if (error.message === 'Нельзя автоматически подтвердить повреждённый ожидающий профиль') errorCode = 'auth_pending_profile';
              else if (error.message === 'В системе не определен TELEGRAM_BOT_TOKEN') errorCode = 'auth_configuration';
              auth_body_kind = errorCode === 'auth_http_400' ? 'json-other-message' : 'json-known-message';
            } else if (auth_body_kind !== 'empty') {
              auth_body_kind = 'json-other-shape';
            }
          } catch (e) {}
        }
        if (errorCode === 'auth_expired' && canReconnect) {
          try {
            var launch = JSON.parse(window.sessionStorage.getItem('telegram_mini_app_launch'));
            if (launch && launch.hash === launchHash) {
              var storedAuth = JSON.parse(get_stored_auth_raw());
              if (storedAuth && storedAuth.user_id === launch.user_id && storedAuth.auth_token) {
                var resumed = await fetch(authUrl.toString(), {
                  ...authOptions,
                  redirect: 'error',
                  headers: { ...authOptions.headers, Authorization: 'Token ' + storedAuth.auth_token }
                });
                if (resumed.ok) {
                  response = resumed;
                  auth_response_at = Date.now();
                  auth_status = Number(response.status) || null;
                }
              }
            }
          } catch (e) {}
        }
        if (!response.ok) {
          set_telegram_web_app_auth_error(errorCode);
          return null;
        }
      }
      telegram_auth_stage = 'body';
      var data = await response.json();
      if (!data || typeof data !== 'object' || Array.isArray(data) || !data.auth_token) {
        set_telegram_web_app_auth_error('auth_response_invalid');
        return null;
      }
      var sessionData = { ...data };
      delete sessionData.group_map_guest;
      store_auth_data(sessionData);
      if (canReconnect && data.user_id && !data.group_map_guest) {
        try {
          window.sessionStorage.setItem('telegram_mini_app_launch', JSON.stringify({
            hash: launchHash, user_id: data.user_id
          }));
        } catch (e) {}
      }
      auth_result = 'complete';
      return data;
    } catch (e) {
      auth_result = auth_response_at === null ? 'transport_error' : 'body_error';
      set_telegram_web_app_auth_error('auth_network_error');
      return null;
    }
  }

  var telegram_web_app_auth_promise = authenticate_telegram_web_app();

  function remove_authdata_token_from_url() {
    if (!window.history || !window.history.replaceState) return;
    var url = new URL(window.location.href);
    url.searchParams.delete('authdata_token');
    window.history.replaceState(window.history.state, document.title, url.toString());
    window.DOCUMENT_URL = new URL(window.location.href);
  }

  async function redeem_authdata_token() {
    var token = new URLSearchParams(window.location.search).get('authdata_token');
    if (!token) return null;
    authdata_token_pending = true;

    var url = new URL('/api/token/authdata/', window.get_api_url());
    url.searchParams.set('token', token);

    try {
      var response = await fetch(url.toString(), {
        method: 'GET',
        credentials: 'omit'
      });
      if (!response.ok) return null;
      var data = await response.json();
      if (!data || typeof data !== 'object' || Array.isArray(data) || !data.auth_token) return null;
      store_auth_data(data);
      remove_authdata_token_from_url();
      return data;
    } catch (e) {
      return null;
    } finally {
      authdata_token_pending = false;
    }
  }

  var authdata_token_promise = redeem_authdata_token();

  window.redeem_authdata_token = function redeem_authdata_token_once() {
    return authdata_token_promise;
  };

  window.get_telegram_auth_diagnostics = function () {
    var webApp = window.Telegram && window.Telegram.WebApp;
    var initLength = webApp && typeof webApp.initData === 'string' ? webApp.initData.length : 0;
    return [
      'Этап: ' + window.get_telegram_auth_stage(),
      'Время UTC: ' + new Date(auth_request_at === null ? auth_started : auth_request_at).toISOString(),
      'Релиз: ' + (auth_release ? auth_release[0] : 'неизвестно'),
      'Запуск: ' + (auth_launch_source || 'неизвестно'),
      'Время: ' + (Date.now() - auth_started) + ' мс',
      'Запрос начат: ' + (auth_request_at === null ? 'нет' : (auth_request_at - auth_started) + ' мс'),
      'Ответ получен: ' + (auth_response_at === null ? 'нет' : (auth_response_at - auth_started) + ' мс'),
      'Адрес: ' + (auth_url || 'ещё не определён'),
      'Запрос: ' + (auth_request_at !== null && auth_response_at === null && auth_result === 'pending' ? 'ожидает ответ' : auth_result),
      'HTTP: ' + (auth_status || 'нет'),
      'Content-Type: ' + (auth_content_type || 'нет'),
      'Тело HTTP 400: ' + (auth_body_kind || 'нет'),
      'ID запроса: ' + (auth_request_id || 'нет'),
      'Telegram SDK: ' + (webApp ? 'есть' : 'нет'),
      'initData: ' + (initLength ? 'есть, длина ' + initLength : 'нет'),
      'Сеть: ' + (window.navigator && typeof window.navigator.onLine === 'boolean' ? (window.navigator.onLine ? 'online' : 'offline') : 'неизвестно'),
      'Видимость: ' + (/^(visible|hidden|prerender)$/.test(document.visibilityState) ? document.visibilityState : 'неизвестно')
    ].join('\n');
  };

  window.get_telegram_auth_stage = function () {
    return authdata_token_pending ? 'redeem' : telegram_auth_stage;
  };

  window.check_auth = async function check_auth(required, freshTelegram) {
    if (freshTelegram) return telegram_web_app_auth_promise;
    var redeemedAuthData = await window.redeem_authdata_token();
    if (redeemedAuthData) return redeemedAuthData;

    var miniAppAuthData = await telegram_web_app_auth_promise;
    if (miniAppAuthData) return miniAppAuthData;
    if (new URLSearchParams(window.location.search).get('mini_app') === '1') {
      var errorCode = window.telegram_web_app_auth_error;
      var loading = document.getElementById('map-loading');
      if (loading && errorCode && errorCode !== 'redirected') {
        loading.textContent = 'Не удалось авторизовать карту в Telegram (' + errorCode + '). Откройте карту повторно из Telegram.';
        loading.hidden = false;
      }
      return null;
    }

    var raw = get_stored_auth_raw();
    if (!raw) {
      if (required) {
        var modal = document.getElementById('dialogModal');
        var text = document.getElementById('dialogText');
        if (text) text.textContent = 'Требуется авторизация через Telegram.';
        if (modal) modal.style.display = 'block';
      }
      return null;
    }
    try {
      return JSON.parse(raw);
    } catch (e) {
      return null;
    }
  };

  function graph_nodes_scanner(onNodes, onComplete, signal) {
    var depth = 0, started = false, disabled = false, stringMode = false, escaped = false;
    var stringRaw = '', stringIsKey = false, topState = 'key', topKey = null;
    var nodesDepth = 0, nodeRaw = '', batch = [], nodesSeen = 0;
    async function emit() {
      if (batch.length) {
        var rows = batch;
        batch = [];
        if (signal && signal.aborted) throw new Error('Request aborted');
        await onNodes(rows);
        if (signal && signal.aborted) throw new Error('Request aborted');
      }
    }
    async function finishNode() {
      if (nodeRaw.trim()) {
        try { batch.push(JSON.parse(nodeRaw)); } catch (_) { /* Final response parse reports malformed JSON. */ }
        if (batch.length >= 100) await emit();
      }
      nodeRaw = '';
    }
    return {
      feed: async function (text) {
        if (disabled) return;
        for (var i = 0; i < text.length; i++) {
          var ch = text[i];
          if (nodesDepth && !(depth === nodesDepth && (ch === ',' || ch === ']') && !stringMode)) nodeRaw += ch;
          if (stringMode) {
            if (stringIsKey) stringRaw += ch;
            if (escaped) escaped = false;
            else if (ch === '\\') escaped = true;
            else if (ch === '"') {
              stringMode = false;
              if (stringIsKey) {
                topKey = JSON.parse(stringRaw);
                if (topKey === 'nodes' && ++nodesSeen > 1) throw new Error('Duplicate top-level nodes key');
                topState = 'colon';
              } else if (depth === 1 && topState === 'string') topState = 'after';
            }
            continue;
          }
          if (!started) {
            if (/\s/.test(ch)) continue;
            started = true;
            if (ch !== '{') { disabled = true; return; }
            depth = 1; topState = 'key'; continue;
          }
          if (ch === '"') {
            stringMode = true;
            stringIsKey = depth === 1 && topState === 'key';
            stringRaw = '"';
            if (depth === 1 && topState === 'value') topState = 'string';
            continue;
          }
          if (depth === 1 && topState === 'scalar' && /[\s,}]/.test(ch)) topState = 'after';
          if (ch === '{' || ch === '[') {
            if (depth === 1 && topState === 'value') {
              if (ch === '[' && topKey === 'nodes') nodesDepth = depth + 1;
              topState = 'nested';
            }
            depth++;
            continue;
          }
          if (nodesDepth && depth === nodesDepth && ch === ',') { await finishNode(); continue; }
          if (ch === ']' || ch === '}') {
            if (nodesDepth && depth === nodesDepth && ch === ']') {
              await finishNode(); nodesDepth = 0; await emit();
              if (signal && signal.aborted) throw new Error('Request aborted');
              await onComplete();
              if (signal && signal.aborted) throw new Error('Request aborted');
            }
            depth--;
            if (depth === 1 && topState === 'nested') topState = 'after';
            continue;
          }
          if (depth === 1) {
            if (ch === ':' && topState === 'colon') topState = 'value';
            else if (ch === ',' && topState === 'after') topState = 'key';
            else if (topState === 'value' && !/\s/.test(ch)) topState = 'scalar';
          }
        }
        await emit();
      }
    };
  }

  async function read_response_text(response, onProgress, onGraphNodes, onGraphNodesComplete, signal) {
    if (signal && signal.aborted) throw new Error('Request aborted');
    var rawTotal = response.headers.get('content-length');
    var total = /^\d+$/.test(rawTotal || '') ? Number(rawTotal) : null;
    var report = typeof onProgress === 'function' ? onProgress : null;
    var streamGraph = response.ok && /(?:^|\s|;)application\/json(?:\s|;|$)/i.test(response.headers.get('content-type') || '')
      && typeof onGraphNodes === 'function';
    if (!report && !streamGraph) return response.text();
    if (!response.body || typeof response.body.getReader !== 'function') {
      var text = await response.text();
      if (signal && signal.aborted) throw new Error('Request aborted');
      if (report) report({ received: new TextEncoder().encode(text).byteLength, total: total });
      if (streamGraph) {
        var fallbackScanner = graph_nodes_scanner(onGraphNodes, onGraphNodesComplete || function () {}, signal);
        await fallbackScanner.feed(text);
        if (signal && signal.aborted) throw new Error('Request aborted');
      }
      return text;
    }

    var reader = response.body.getReader();
    var chunks = [];
    var received = 0;
    var decoder = new TextDecoder();
    var scanner = streamGraph ? graph_nodes_scanner(onGraphNodes, onGraphNodesComplete || function () {}, signal) : null;
    var abortReader = function () { reader.cancel().catch(function () {}); };
    if (signal) signal.addEventListener('abort', abortReader, { once: true });
    try {
      if (report) report({ received: 0, total: total });
      while (true) {
        var chunk = await reader.read();
        if (signal && signal.aborted) throw new Error('Request aborted');
        if (chunk.done) break;
        chunks.push(chunk.value);
        received += chunk.value.byteLength;
        if (report) report({ received: received, total: total });
        if (scanner) await scanner.feed(decoder.decode(chunk.value, { stream: true }));
        if (signal && signal.aborted) throw new Error('Request aborted');
      }
      if (scanner) {
        await scanner.feed(decoder.decode());
      }
    } catch (e) {
      await reader.cancel().catch(function () {});
      throw e;
    } finally {
      if (signal) signal.removeEventListener('abort', abortReader);
      reader.releaseLock();
    }
    var bytes = new Uint8Array(received);
    var offset = 0;
    chunks.forEach(function (chunk) {
      bytes.set(chunk, offset);
      offset += chunk.byteLength;
    });
    if (signal && signal.aborted) throw new Error('Request aborted');
    return new TextDecoder().decode(bytes);
  }

  window.api_request = async function api_request(url, options) {
    options = options || {};
    var requestUrl = url instanceof URL ? url : new URL(String(url), window.location.origin);
    if (options.params) {
      Object.keys(options.params).forEach(function (key) {
        var value = options.params[key];
        if (value !== undefined && value !== null) requestUrl.searchParams.set(key, value);
      });
    }

    var init = {
      method: options.method || 'GET',
      headers: {},
      credentials: 'omit'
    };
    if (options.signal) init.signal = options.signal;

    if (options.auth_token) {
      init.headers.Authorization = 'Token ' + options.auth_token;
    }
    if (options.json) {
      init.headers['Content-Type'] = 'application/json';
      init.body = JSON.stringify(options.json);
    } else if (options.form_data) {
      var form = new FormData();
      Object.keys(options.form_data).forEach(function (key) {
        var value = options.form_data[key];
        if (value !== undefined && value !== null) form.append(key, value);
      });
      init.body = form;
    }

    var errorType = 'network';
    try {
      var response = await fetch(requestUrl.toString(), init);
      errorType = 'processing';
      var contentType = response.headers.get('content-type') || '';
      var responseText = await read_response_text(
        response, options.onProgress, options.onGraphNodes, options.onGraphNodesComplete, options.signal
      );
      errorType = 'parse';
      var data = contentType.indexOf('application/json') >= 0
        ? JSON.parse(responseText)
        : responseText;
      if (options.signal && options.signal.aborted) throw new Error('Request aborted');
      return response.ok
        ? { ok: true, status: response.status, data: data }
        : { ok: false, status: response.status, data: data, errorType: 'http' };
    } catch (e) {
      if ((options.signal && options.signal.aborted) || (e && e.name === 'AbortError')) errorType = 'abort';
      var failure = { ok: false, status: 0, data: { message: e && e.message ? e.message : String(e) }, errorType: errorType };
      if (response && (errorType === 'parse' || errorType === 'processing')) failure.httpStatus = response.status;
      return failure;
    }
  };

  var miniAppErrors = new WeakMap();
  var miniAppErrorLabels = {
    network: 'Ошибка сети',
    parse: 'Не удалось прочитать ответ',
    processing: 'Не удалось обработать ответ',
    http: 'Ошибка сервера',
    unknown: 'Неизвестная ошибка'
  };
  var miniAppErrorButtonStyle = 'min-height:48px;min-width:48px;color:inherit;background:transparent';

  window.clearMiniAppError = function clearMiniAppError(target) {
    var state = miniAppErrors.get(target);
    if (!state) return;
    state.panel.remove();
    miniAppErrors.delete(target);
  };

  window.showMiniAppError = function showMiniAppError(target, options) {
    if (!target) return;
    var error = options.error;
    if (error && (error.errorType === 'abort' || error.name === 'AbortError')) return;
    var type = error && error.errorType;
    if (!Object.prototype.hasOwnProperty.call(miniAppErrorLabels, type)) type = 'unknown';
    var httpStatus = error && (error.httpStatus || error.status);
    var status = Number.isInteger(httpStatus) && httpStatus >= 100 && httpStatus <= 599
      ? ' (HTTP ' + httpStatus + ')' : '';
    var diagnostic = options.operation + '\n' + miniAppErrorLabels[type] + status;
    var retry = !options.background && typeof options.retry === 'function' ? options.retry : null;
    var background = Boolean(options.background);
    var previous = miniAppErrors.get(target);
    if (previous && previous.title === options.title && previous.diagnostic === diagnostic
        && previous.background === background && Boolean(previous.retry) === Boolean(retry)
        && previous.panel.parentNode === target) {
      previous.retry = retry;
      return;
    }

    window.clearMiniAppError(target);
    var panel = document.createElement('div');
    var state = { panel: panel, title: options.title, diagnostic: diagnostic, retry: retry, background: background };
    var title = document.createElement('div');
    title.setAttribute('role', 'status');
    title.textContent = options.title;
    panel.append(title);
    if (!background) {
      panel.style.cssText = 'padding:8px 12px;border:1px solid currentColor;border-radius:8px';
      if (retry) {
        var retryButton = document.createElement('button');
        retryButton.type = 'button';
        retryButton.textContent = 'Повторить';
        retryButton.style.cssText = miniAppErrorButtonStyle;
        retryButton.addEventListener('click', async function () {
          if (retryButton.getAttribute('aria-disabled') === 'true') return;
          retryButton.setAttribute('aria-disabled', 'true');
          try {
            await state.retry();
          } catch (error) {
            if (miniAppErrors.get(target) === state) {
              window.showMiniAppError(target, { ...options, retry: state.retry, error: error });
            }
          } finally {
            retryButton.removeAttribute('aria-disabled');
          }
        });
        panel.append(retryButton);
      }

      var details = document.createElement('details');
      var summary = document.createElement('summary');
      summary.textContent = 'Подробности';
      summary.style.cssText = 'min-height:48px;line-height:48px;cursor:pointer';
      var text = document.createElement('pre');
      text.textContent = diagnostic;
      text.style.cssText = 'white-space:pre-wrap;overflow-wrap:anywhere;user-select:text;-webkit-user-select:text';
      var copy = document.createElement('button');
      copy.type = 'button';
      copy.textContent = 'Скопировать';
      copy.style.cssText = miniAppErrorButtonStyle;
      var copyStatus = document.createElement('div');
      copyStatus.setAttribute('role', 'status');
      copy.addEventListener('click', async function () {
        try {
          await navigator.clipboard.writeText(diagnostic);
          copyStatus.textContent = 'Скопировано';
        } catch {
          copyStatus.textContent = 'Выделите текст подробностей и скопируйте вручную.';
        }
      });
      details.append(summary, text, copy, copyStatus);
      panel.append(details);
    }
    miniAppErrors.set(target, state);
    target.append(panel);
  };

  window.api_alert = function api_alert(response, prefix) {
    if (response && response.ok) return false;
    var message = prefix || 'Ошибка доступа к системе';
    if (response && response.data) {
      if (typeof response.data === 'string') message += ': ' + response.data;
      else if (response.data.message) message += ': ' + response.data.message;
      else if (response.data.detail) message += ': ' + response.data.detail;
    }
    alert(message);
    return true;
  };

  document.addEventListener('click', function (event) {
    if (event.target && event.target.classList && event.target.classList.contains('d-modal-close')) {
      var modal = document.getElementById('dialogModal');
      if (modal) modal.style.display = 'none';
    }
  });
})();
