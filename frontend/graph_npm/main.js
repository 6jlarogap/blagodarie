//
//  graph/main.js
//

// Доступ к странице может быть авторизован, см. public/js/funcs.js:check_auth()
//
// Возможные параметры (?параметр1=...&параметр2= ...), в порядке их рассмотрения
// (если задан параметр выше, то идущие ниже вслед за ним игнорируются):
//
//  tg_group_chat_id    ид группы/канала в телеграме, показ связей доверия участников группы.
//  tgr
//
//  user_genesis_tree=<uuid или id>
//                      Дерево родства
//                  При этом возможны параметры:
//      depth           начальная глубина глубина поиска по рекурсии родства от user с uuid,
//                      по умолчанию 2, до дедов, внуков
//      up              поиск только к предкам,
//                          без вяких ответвлений на дядей, двоюродных бабушек и т.п.
//      down            поиск только к потомкам,
//                          без вяких ответвлений на племянников, внучатых племянниц и т.п.
//                      По щелчку на родственников из меню можно разворачиваться новые узлы
//                      вне начальной глубины или идущие от линии прямого родства боковые
//                      связи (мама сына при движении вниз по прямому родству /down/,
//                      брат при движении вверх /up/).
//                      При любых up/down линия прямого родства выделяется другим цветом.
//
//  user_genesis_path=<uuid1>,<uuid2> или <short_id1, short_id2>
//                      Путь родства между user с <uuid1> и user c <uuid2>
//                  При этом возможен параметр:
//      depth           глубина поиска по рекурсии родства от user с uuid1 до user c uuid2
//
//  user_trust_path=<uuid1>,<uuid2> или <short_id1, short_id2>
//                      Путь доверий/знакомств между user с uuid1 и user c uuid2
//                  При этом возможен параметр:
//      depth           глубина поиска по рекурсии доверия от user с uuid1 до user c uuid2
//
//  user_trusts=<uuid> или <short_id>
//                      Все связи доверия от пользователя с <uuid>,
//                      а также связи доверия тех, кто ему (ей) доверял или не доверял
//
//  offer_uuid=<ид опроса- предложения (offer) в телеграме>
//                      Показ того, кто на что отвечал, связей доверия среди отвечавших
//
//  tg_poll_id=<ид опроса телеграма>
//                      Показ того, кто на что отвечал, связей доверия среди отвечавших
//
//  videoid=<Ид видео>
//                      Показ того, кто какие лайки ставил на видео
//                  Еще параметр такой страницы:
//      source          Источник видео, по умолчанию 'yt' (Youtube)
//                  При этом возможны еще параметры:
//      f:              с такой секунды видео начинать
//      t:              по какую секунду видео показывать
//
//  rod=<не_пусто> или dover=<не_пусто>
//                      показ всех родственных связей и/или связей доверия
//      rod=<(не)пусто>          показ родственных связей, от родителя к потомку
//      dover=<(не)пусто>        показ связей доверия
//      withalone=<(не)пусто>    показ людей, у которых нет родственных связей (если задан rod)
//                              и/или нет связей доверия (если задан dover)
//                              Параметр действует, если не указаны ни q, ни f, т.е
//                              при просмотре всех! Тогда можно выбрать, показывать ли всех
//                              только со связями (withalone= или отсутствует withalone)
//                              или вообще всех (withalone=on).
//                  Параметры такой страницы:
//      f               (from). Начало выборки, по умолчанию 0
//      q               (quantity). Сколько выбирать на странице, по умолчанию всё после f.
//
//  Если не задан ни один из перечисленных выше параметров,
//  в том числе если в url нет параметров, то это соответствует вызову с
//      ?rod=on&dover=on&withalone=on&f=0&q=25
//

import * as THREE from 'three';
import SpriteText from 'three-spritetext';
import ForceGraph3D from '3d-force-graph';
import { DragControls } from 'three/examples/jsm/controls/DragControls.js';
import { bindRenderLifecycle, capGraphFrameRate } from './render-lifecycle.js';
import { applyGroupGraphAccessibility, isGroupGraphMessage } from './group-graph-message.js';
import { createPhotoTextureCache, DEFAULT_NODE_SIZE, nodePhotoUrl, nodeSize } from './node-visual.js';
import { createNetworkNodes, networkLinkColor, networkNodeRadius } from './network-visual.js';
import { calculateNetworkLayout } from './network-layout.js';
import { allTrustPathLinks } from './trust-path-button.js';
import { clearServiceGraph as clearScopedServiceGraph, clearServiceSelection as clearScopedServiceSelection,
    createServiceParticipantsReader, hasServiceOfferParameter } from './service-participants.js';
import { mergeGraphLinks, mergeGraphNodes } from './progressive-graph.js';

(async function() {
// ----------

    const embedded_group = window.parent !== window && new URLSearchParams(window.location.search).get('group_embed') === '1';
    if (embedded_group) applyGroupGraphAccessibility(document);

    const c_nfa = ' ';
    const c_collapsed = '+';
    const c_expanded = '-';

    // Операции, которые возможны для запуска ссылкой
    // для телеграма типа:
    // https://t.me/<bot_username>?start=<start_prefix>-<username>
    // Пока только t: trust, которое устанавливает
    // доверие от авторизованного юзера
    //
    const trust_operations = {
        trust: { op: 3, start_prefix: 't' },
        thank: { op: 1, start_prefix: 'th' }
    }
    const genesis_operations = {
        set_father: { op:  9},
        set_mother: { op: 10}
    }
    const paginate_users_count = 25;

    const attitudes = {
        acq: 'a',       // знаком
        trust: 't',     // доверяет
        mistrust: 'mt'  // не доверяет
    }

    function expand_collapse_sign (node) {
        let result;
        let do_up = parm_up && node.up && 'lateral_links' in node && node.lateral_links.length == 0;
        let do_down = parm_down && node.down && 'lateral_links' in node && node.lateral_links.length == 0;
        if      (do_up || do_down)              result = c_nfa;
        else if (node.tree_links.length == 0)   result = c_nfa;
        else if (node.collapsed)                result = c_collapsed;
        else                                    result = c_expanded;
        return result;
    }

    //  При проходе по разворачиваему родственному дереву у узла
    //  может затеряться связь с другим свернутым узлом.
    //
    //  Например:   развернули человека, появились его папа с мамой, оба свернутые.
    //              Разворачиваем папу, в дереве появляется его дети,
    //              все свернутые. Поскольку дети свернутые, то у них
    //              не будет связи с их свернутой мамой!
    //  Но это только если идём по дереву с завихрениями типа я - папа - дед - дядя,
    //  при проходе по прямым потомкам и/или прямым предкам такого быть не должно.
    //  Для этого объекты d_visible_nodes, d_visible_links, чтоб быстрее
    //  искать потерянного родителя по видимым узлам и связям после того как
    //  эти узлы, связи построены.

    let d_visible_links = {};
    let d_visible_nodes = {};
    const link_sep = '~';

    function get_pruned_tree() {
        const visible_nodes = [];
        const visible_links = [];

        d_visible_links = {};
        d_visible_nodes = {};
        const link_sep = '~';

        (function traverse_tree(node = nodes_by_id[root_node.id]) {

            if (node.id in d_visible_nodes) return;
            visible_nodes.push(node);
            d_visible_nodes[node.id] = true;
            let do_up = parm_up && node.up && 'lateral_links' in node;
            let do_down = parm_down && node.down && 'lateral_links' in node;
            if (node.collapsed && !do_up && !do_down) return;

            // tree_links: направление развертывания по дереву от корня к окраинам

            visible_links.push(...node.tree_links);
            node.tree_links.forEach(link => {
                const source = ((typeof link.source) === 'object') ? link.source.id : link.source;
                const target = ((typeof link.target) === 'object') ? link.target.id : link.target;
                d_visible_links[(source).toString() + link_sep + (target).toString()] = true;
            });

            node.tree_links
                .map(link => nodes_by_id[link.t_target])
                .forEach(traverse_tree);
        })();

        for (const node of visible_nodes) {
            const what = expand_collapse_sign(node);
            node.first_name = node.first_name_orig + (what != c_nfa ? ' (' + what + ')' : '');
            for (const moth_or_fath in node.parents) {
                const parent_id = node.parents[moth_or_fath];
                if (!d_visible_nodes[parent_id]) continue;
                if (d_visible_links[(parent_id).toString() + link_sep + (node.id).toString()]) continue;
                visible_links.push({
                    source: parent_id,
                    target: node.id,
                    is_child: true
                });
                // если нашелся один потерянный родитель, то второй точно не терялся
                break;
            }
        }
        return { nodes: visible_nodes, links: visible_links };
    };

    function node_text_color(node, format) {
        // dark red
        let color = format == 'rgba' ? 'rgba(139, 0, 0, 0.8)' : '#8B0000';
        if (parm_user_genesis_tree) {
            // green or darkred or blue if up or down
            color = (node.up || node.down)
                    // blue
                ?   (format == 'rgba' ? 'rgba(0, 51, 204, 0.8)' : '#0033cc')
                :   (
                        node.tree_links.length
                            ?
                                // blue
                                (format == 'rgba' ? 'rgba(51, 102, 0, 0.8)' : '#336600')
                            :
                                // dark red
                                // (format == 'rgba' ? 'rgba(139, 0, 0, 0.8)' : '#8B0000')

                                // blue
                                (format == 'rgba' ? 'rgba(51, 102, 0, 0.8)' : '#336600')
                    );
        }
        return color;
    }

    function link_color(link, format) {
        // blue, для прямого родства
        let color_relation = format == 'rgba' ? 'rgba(0, 51, 204, 0.8)' : '#0033cc';
        if (parm_user_genesis_tree) {
            const source = ((typeof link.source) === 'object') ? link.source : nodes_by_id[link.source];
            const target = ((typeof link.target) === 'object') ? link.target : nodes_by_id[link.target];
            if (!(source.up && target.up || source.down && target.down)) {
                // не прямое родство
                // dark green
                color_relation = format == 'rgba' ? 'rgba(51, 102, 0, 0.8)' : '#336600';
                // if (source.tree_links.length == 0 || target.tree_links.length == 0) {
                    // ветвь в тупик
                    // dark red
                    // color_relation = format == 'rgba' ? 'rgba(139, 0, 0, 0.8)' : '#8B0000';
                // } else {
                    // дальше что-то есть
                    // dark green
                    // color_relation = format == 'rgba' ? 'rgba(51, 102, 0, 0.8)' : '#336600';
                // }
            }
            return color_relation;
        }
        const color_poll = color_relation;
        const color_acq = format == 'rgba' ? 'rgba(204, 163, 0, 0.8)' : '#cca300';          // btw yellow & green
        const color_trust = format == 'rgba' ? 'rgba(0, 100, 0, 0.8)' : '#006400';          // Green
        const color_not_trust = format == 'rgba' ? 'rgba(255, 0, 0, 0.8)' : '#ff0000';      // red
        if (link.is_poll || link.is_offer || link.is_video_vote) {
            return color_poll;
        } else if (link.is_child && (parm_rod || parm_user_genesis_path)) {
            return color_relation;
        } else if (link.attitude == attitudes.acq) {
            return color_acq;
        } else if (link.attitude == attitudes.trust) {
            return color_trust;
        } else {
            return color_not_trust;
        }
    }

    // Параметр: требуется ли авторизация
    //
    const auth_data = await check_auth(false);
    const service_mode = hasServiceOfferParameter(window.location.search);

    function create_graph_history(browser, button, isServiceMode) {
        const pendingKey = 'blagodarie.graph-history.pending.v1';
        const stateKey = '__blagodarieGraphHistory';
        button.hidden = true;
        const normalize = value => {
            const url = new URL(value, browser.location.href);
            url.searchParams.delete('authdata_token');
            return url;
        };
        const sameGraphPage = url => url.origin === browser.location.origin && url.pathname === browser.location.pathname;
        const validMark = (mark, url) => mark?.version === 1 && mark.url === url.href &&
            Number.isInteger(mark.depth) && mark.depth >= 0 && Number.isInteger(mark.baseLength) &&
            typeof mark.chain === 'string' && sameGraphPage(url) &&
            (mark.depth === 0 ? mark.previous === null : typeof mark.previous === 'string' && sameGraphPage(normalize(mark.previous)));
        const writeMark = (mark, url) => {
            const state = browser.history.state;
            if (state !== null && (typeof state !== 'object' || Array.isArray(state))) return false;
            browser.history.replaceState({ ...(state || {}), [stateKey]: mark }, '', url.href);
            return true;
        };
        const profileTarget = (mode, username) => {
            const target = normalize(browser.location.href);
            for (const key of ['user_genesis_tree', 'user_genesis_path', 'user_trust_path', 'user_trusts',
                'tg_group_chat_id', 'tgr', 'tg_poll_id', 'videoid', 'source', 'depth', 'up', 'down']) {
                target.searchParams.delete(key);
            }
            target.searchParams.set(mode, username);
            if (mode === 'user_genesis_tree') {
                target.searchParams.set('up', 'on');
                target.searchParams.set('down', 'on');
                target.searchParams.set('depth', '2');
            }
            return normalize(target.href);
        };
        let storage;
        let mark = null;
        const navigate = (mode, username) => {
            if (isServiceMode) return false;
            const target = profileTarget(mode, username);
            if (storage && mark && validMark(mark, normalize(browser.location.href))) {
                try {
                    storage.setItem(pendingKey, JSON.stringify({
                        target: target.href, context: target.search + target.hash,
                        source: normalize(browser.location.href).href, expectedLength: browser.history.length + 1,
                        sourceDepth: mark.depth, depth: mark.depth + 1, baseLength: mark.baseLength, chain: mark.chain,
                    }));
                } catch {}
            }
            browser.location.href = target.href;
            return true;
        };
        if (isServiceMode) return { navigate };
        try {
            if (!browser.history?.replaceState || !browser.history.back) return { navigate };
            storage = browser.sessionStorage;
            const url = normalize(browser.location.href);
            storage.getItem(pendingKey);
            const state = browser.history.state;
            const saved = state && state[stateKey];
            if (validMark(saved, url) && browser.history.length >= saved.baseLength + saved.depth) {
                mark = saved;
            } else {
                let pending;
                try { pending = JSON.parse(storage.getItem(pendingKey) || 'null'); } catch {}
                const source = pending && normalize(pending.source);
                const matches = pending && pending.target === url.href &&
                    pending.context === url.search + url.hash && pending.expectedLength === browser.history.length &&
                    Number.isInteger(pending.depth) && pending.depth === pending.sourceDepth + 1 &&
                    Number.isInteger(pending.baseLength) && typeof pending.chain === 'string' &&
                    source && sameGraphPage(source);
                if (matches) {
                    mark = { version: 1, url: url.href, depth: pending.depth, baseLength: pending.baseLength,
                        chain: pending.chain, previous: source.href };
                    if (!writeMark(mark, url)) mark = null;
                    storage.removeItem(pendingKey);
                } else {
                    storage.removeItem(pendingKey);
                    const root = { version: 1, url: url.href, depth: 0, baseLength: browser.history.length,
                        chain: url.href, previous: null };
                    if (writeMark(root, url)) mark = root;
                }
            }
            if (!mark || !validMark(mark, url)) return { navigate };
            button.hidden = !(mark.depth > 0 && browser.history.length >= mark.baseLength + mark.depth);
            button.addEventListener('click', () => {
                if (!button.hidden && mark.depth > 0 && browser.history.length >= mark.baseLength + mark.depth) {
                    browser.history.back();
                }
            });
        } catch {
            return { navigate };
        }
        return { navigate };
    }
    const graph_history = create_graph_history(window, document.querySelector('#graph-back-button'), service_mode);
    const service_offer_sid = get_parm('service_offer_sid') || '';

    let nodes_by_id = false;
    let root_node = false;

    let parm_tg_group_chat_id = parseInt(get_parm('tg_group_chat_id') || get_parm('tgr'));
    let parm_f = parseInt(get_parm('f'));
    let parm_q = parseInt(get_parm('q'));

    let parm_rod = get_parm('rod') || '';
    let parm_dover=get_parm('dover') || '';;
    let parm_withalone = get_parm('withalone') || '';
    let trust_graph_route = false;
    let full_graph_route = false;
    const photos_off = get_parm('photos') === 'off';

    const parm_user_genesis_name = 'user_genesis_tree';
    let parm_user_genesis_tree = get_parm(parm_user_genesis_name);
    let parm_user_genesis_path = get_parm('user_genesis_path') || '';
    let parm_user_trust_path = get_parm('user_trust_path') || '';
    const parm_user_trusts_name = 'user_trusts';
    let parm_user_trusts = get_parm(parm_user_trusts_name);

    let parm_tg_poll_id = get_parm('tg_poll_id') || '';
    let parm_offer_uuid = get_parm('offer_uuid') || '';

    let parm_videoid = get_parm('videoid') || '';
    let parm_source = '';
    if (parm_videoid) parm_source = get_parm('source') || 'yt';

    const r_id1_id2 = /\,/;
    let parm_depth = '';
    let parm_up = '';
    let parm_down = '';
    if (parm_user_genesis_tree) {
        if (!r_id1_id2.test(parm_user_genesis_tree)) {
            parm_depth = get_parm('depth') || 2;
            parm_up = get_parm('up') || '';
            parm_down = get_parm('down') || '';
        } else {
            parm_user_genesis_tree = '';
        }
    }
    if (parm_user_genesis_path) {
        if (r_id1_id2.test(parm_user_genesis_path)) {
            parm_depth = get_parm('depth') || '';
        } else {
            parm_user_genesis_path = '';
        }
    }
    if (parm_user_trust_path) {
        if (r_id1_id2.test(parm_user_trust_path)) {
            parm_depth = get_parm('depth') || '';
        } else {
            parm_user_trust_path = '';
        }
    }

    if (service_mode) {
        parm_tg_group_chat_id = NaN;
        parm_f = NaN;
        parm_q = NaN;
        parm_rod = parm_dover = parm_withalone = '';
        parm_user_genesis_tree = parm_user_genesis_path = parm_user_trust_path = '';
        parm_user_trusts = parm_tg_poll_id = parm_offer_uuid = parm_videoid = '';
        parm_source = '';
        parm_depth = parm_up = parm_down = '';
    }

    const api_url = get_api_url();
    let api_get_parms;
    if (service_mode) {
        api_get_parms = '/api/service/participants?offer_sid=' + encodeURIComponent(service_offer_sid);
    } else if (parm_tg_group_chat_id) {
        api_get_parms =
            '/api/getstats/user_connections_graph?fmt=3d-force-graph' +
            '&number=0' +
            '&tg_group_chat_id=' + parm_tg_group_chat_id;
        parm_user_genesis_tree = '';
        parm_user_genesis_path = '';
        parm_user_trust_path = '';
        parm_user_trusts = '';
        parm_offer_uuid = '';
        parm_tg_poll_id = '';
        parm_videoid = '';
        parm_rod = ''; parm_dover = '';
    } else if (parm_user_genesis_tree) {
        api_get_parms =
            '/api/profile_genesis?id=' + parm_user_genesis_tree +
            '&fmt=3d-force-graph' +
            '&depth=' + parm_depth +
            '&up=' + parm_up +
            '&down=' + parm_down + '&new=on'
        ;
        parm_user_genesis_path = '';
        parm_user_trust_path = '';
        parm_user_trusts = '';
        parm_offer_uuid = '';
        parm_tg_poll_id = '';
        parm_videoid = '';
        parm_rod = ''; parm_dover = '';
    } else if (parm_user_genesis_path) {
        document.title = 'Благо Рода: путь родства';
        api_get_parms =
            '/api/profile_genesis?id=' + parm_user_genesis_path + '&fmt=3d-force-graph&depth=' + parm_depth;
        parm_user_trust_path = '';
        parm_user_trusts = '';
        parm_offer_uuid = '';
        parm_tg_poll_id = '';
        parm_videoid = '';
        parm_rod = ''; parm_dover = '';
    } else if (parm_user_trust_path) {
        document.title = 'Благо Рода: путь доверий/знакомств';
        api_get_parms =
            '/api/profile_trust?id=' + parm_user_trust_path + '&fmt=3d-force-graph&depth=' + parm_depth;
        parm_user_trusts = '';
        parm_offer_uuid = '';
        parm_tg_poll_id = '';
        parm_videoid = '';
        parm_rod = ''; parm_dover = '';
    } else if (parm_user_trusts) {
        api_get_parms =
            '/api/profile_graph?fmt=3d-force-graph&id=' + parm_user_trusts;
        parm_offer_uuid = '';
        parm_tg_poll_id = '';
        parm_videoid = '';
        parm_rod = ''; parm_dover = '';
    } else if (parm_offer_uuid) {
        api_get_parms =
            '/api/offer/results/?offer_uuid=' + parm_offer_uuid;
        parm_tg_poll_id = '';
        parm_videoid = '';
        parm_rod = ''; parm_dover = '';
    } else if (parm_tg_poll_id) {
        api_get_parms =
            '/api/bot/poll/results/?tg_poll_id=' + parm_tg_poll_id;
        parm_videoid = '';
        parm_rod = ''; parm_dover = '';
    } else if (parm_videoid) {
        api_get_parms =
            '/api/wote/vote/graph/' +
            '?videoid=' + parm_videoid +
            '&source=' + parm_source;
        if (!isNaN(parm_f)) {
            api_get_parms += '&from=' + parm_f;
        }
        let parm_to = parseInt(get_parm('t'));
        if (!isNaN(parm_to)) {
            api_get_parms += '&to=' + parm_to;
        }
        parm_rod = ''; parm_dover = '';
    } else if (parm_rod || parm_dover || (photos_off && parm_withalone)) {
        full_graph_route = true;
        trust_graph_route = parm_dover === 'on' && !parm_rod && !parm_withalone && isNaN(parm_f) && isNaN(parm_q);
        api_get_parms =
            '/api/profile_genesis/all?fmt=3d-force-graph' +
            '&dover=' + parm_dover +
            '&rod=' + parm_rod +
            '&withalone=' + parm_withalone;
        if (!isNaN(parm_f)) {
            if (parm_f < 0) parm_f = Math.abs(parm_f);
            api_get_parms += '&from=' + parm_f;
        }
        if (!isNaN(parm_q)) {
            if (parm_q < 0) parm_q = Math.abs(parm_q);
            api_get_parms += '&number=' + parm_q;
        }
    } else if (!isNaN(parm_f) || !isNaN(parm_q)) {
        full_graph_route = true;
        parm_rod = 'on';
        parm_dover = 'on';
        parm_withalone = 'on';
        api_get_parms =
            '/api/profile_genesis/all?fmt=3d-force-graph' +
            '&dover=' + parm_dover +
            '&rod=' + parm_rod +
            '&withalone=' + parm_withalone;
        if (!isNaN(parm_f)) {
            if (parm_f < 0) parm_f = Math.abs(parm_f);
        } else {
            parm_f = 0;
        }
        api_get_parms += '&from=' + parm_f;
        if (!isNaN(parm_q)) {
            if (parm_q < 0) parm_q = Math.abs(parm_q);
        } else {
            parm_q = paginate_users_count;
        }
        api_get_parms += '&number=' + parm_q;
    } else {
        const layout = get_parm('layout');
        const network_layout = photos_off && (layout === 'space' || layout === 'sphere') ? '&layout=' + layout : '';
        window.location.assign(url_path() + '?f=0&q=' + paginate_users_count + (photos_off ? '&photos=off' : '') + network_layout);
        return;
    }
    const viewer_uuid = service_mode ? '' : auth_data && auth_data.user_uuid || get_parm('viewer_uuid') || '';
    const VIEWER_ANCHOR_BOTTOM_OFFSET = 64;
    let Graph = null;
    let viewer_node = null;
    let viewer_anchor_distance = null;
    let viewer_anchor_active = false;
    let refresh_viewer_anchor = null;
    let viewer_anchor_refresh_frame = null;
    const graph_loading = document.querySelector('#graph-loading');
    const graph_loading_text = document.querySelector('#graph-loading-text');
    const graph_loading_retry = document.querySelector('#graph-loading-retry');
    let graph_loading_active = true;
    let graph_node_count = 0;
    let graph_link_count = 0;

    function set_graph_loading(text, failed = false) {
        graph_loading_text.textContent = text;
        graph_loading.hidden = false;
        graph_loading_retry.hidden = !failed;
    }

    function update_graph_loading(progress) {
        const received = Math.max(0, progress.received || 0);
        const receivedText = `${received} байт`;
        set_graph_loading(`Загружаем людей… ${graph_node_count} загружено (${receivedText}${progress.total === null ? '' : ` из ${progress.total} байт`})`);
    }

    function hide_graph_loading() {
        graph_loading.hidden = true;
    }

    function anchor_viewer_node(nodeObject, node) {
        if (!viewer_anchor_active || !nodeObject || !node || !parm_user_trusts || node.uuid !== viewer_uuid || !Graph || !Graph.camera || !Graph.renderer) return false;
        const renderer = Graph.renderer();
        const camera = Graph.camera();
        const width = renderer.domElement.clientWidth;
        const height = renderer.domElement.clientHeight;
        if (!width || !height) return false;
        camera.updateMatrixWorld();
        const controls = Graph.controls();
        const distance = Math.max(1, camera.position.distanceTo(controls?.target || new THREE.Vector3()));
        if (viewer_anchor_distance === null) viewer_anchor_distance = distance;
        const anchor = Graph.screen2GraphCoords(
            width / 2,
            height - VIEWER_ANCHOR_BOTTOM_OFFSET,
            distance,
        );
        node.x = node.fx = anchor.x;
        node.y = node.fy = anchor.y;
        node.z = node.fz = anchor.z;
        nodeObject.position.copy(anchor);
        const size = nodeSize(node, data && data.root_node) * distance / viewer_anchor_distance;
        nodeObject.scale.set(size, size, size);
        viewer_node = node;
        return true;
    }

    function endpoint_node(endpoint) {
        return typeof endpoint === 'object' ? endpoint : data && data.nodes.find(node => node.id === endpoint);
    }

    function is_viewer_link(link) {
        const source = endpoint_node(link.source);
        const target = endpoint_node(link.target);
        return Boolean(viewer_node && (source === viewer_node || target === viewer_node));
    }

    function refresh_viewer_links() {
        if (!viewer_node || !data) return;
        for (const link of data.links) {
            if (!is_viewer_link(link) || !link.__lineObj) continue;
            const source = endpoint_node(link.source);
            const target = endpoint_node(link.target);
            if (!source || !target) continue;
            const start = new THREE.Vector3(source.x || 0, source.y || 0, source.z || 0);
            const end = new THREE.Vector3(target.x || 0, target.y || 0, target.z || 0);
            const line = link.__lineObj.children && link.__lineObj.children.length
                ? link.__lineObj.children[0]
                : link.__lineObj;
            const distance = start.distanceTo(end);
            if (line && line.position && line.scale && line.parent && distance) {
                link.__curve = null;
                line.position.copy(start);
                line.scale.z = distance;
                const worldEnd = end.clone();
                line.parent.localToWorld(worldEnd);
                line.lookAt(worldEnd);
            }
            const arrow = link.__arrowObj;
            if (arrow && arrow.position && arrow.parent && distance) {
                const arrowLength = 10;
                const endRadius = Math.cbrt(Math.max(0, target.val || 1)) * 4;
                const tailDistance = Math.max(0, distance - endRadius - arrowLength);
                const tail = start.clone().lerp(end, tailDistance / distance);
                const head = start.clone().lerp(end, Math.min(1, (tailDistance + arrowLength) / distance));
                arrow.position.copy(tail);
                arrow.parent.localToWorld(head);
                arrow.lookAt(head);
            }
        }
    }

    const network_view = full_graph_route && photos_off;
    const trackball_controls = trust_graph_route || network_view;
    let network_layout = 'free';
    let apply_network_layout;
    const network_nodes = network_view ? createNetworkNodes(THREE) : null;
    if (network_nodes) {
        window.addEventListener('pagehide', event => {
            if (!event.persisted) network_nodes.dispose();
        });
    }

    const neutral_node_texture = network_view ? null : (() => {
        const canvas = document.createElement('canvas');
        canvas.width = 64;
        canvas.height = 64;
        const context = canvas.getContext('2d');
        context.fillStyle = '#e5e7eb';
        context.strokeStyle = '#94a3b8';
        context.lineWidth = 3;
        context.beginPath();
        context.arc(32, 32, 29, 0, Math.PI * 2);
        context.fill();
        context.stroke();
        return new THREE.CanvasTexture(canvas);
    })();

    const mobile_trust_graph = !network_view && trust_graph_route && window.matchMedia('(pointer: coarse)').matches;
    const load_mobile_photo = mobile_trust_graph ? createPhotoTextureCache(new THREE.TextureLoader()) : null;
    const node_label_height = 0.2;
    let mobile_labels_visible = false;

    function graph_label_visible(node) {
        return !mobile_trust_graph || mobile_labels_visible || node === hovered_node ||
            node === node_current || Boolean(node.__searchHighlight);
    }

    function graph_node_label(node, visible, sprite = node.__threeObj) {
        if (node.__labelObj?.parent !== sprite) node.__labelObj = null;
        if (visible && sprite && !node.__labelObj) {
            const label = new SpriteText(node.first_name, node_label_height, node_text_color(node, 'rgba'));
            label.renderOrder = 12;
            sprite.add(label);
            node.__labelObj = label;
        }
        if (node.__labelObj) node.__labelObj.visible = visible;
        return node.__labelObj;
    }

    function refresh_node_photo(node, material, texture) {
        if (texture) {
            node.__photoTexture = texture;
            material.map = texture;
            material.color.set('#ffffff');
        } else {
            node.__photoFailed = true;
        }
        material.needsUpdate = true;
        if (node.__threeObj) node.__threeObj.visible = true;
        if (render_lifecycle) render_lifecycle.resume();
    }

    function node_draw(node) {
        if (network_nodes) return network_nodes.draw(node);
        const photo_texture = node.__photoTexture || neutral_node_texture;
        const material = new THREE.SpriteMaterial({
            color: '#ffffff',
            map: photo_texture,
        });
        const sprite = new THREE.Sprite(material);
        sprite.renderOrder = 11;
        const size = nodeSize(node, data && data.root_node);
        sprite.scale.set(size, size);
        if (!node.__photoTexture && !node.__photoFailed) {
            const url = nodePhotoUrl(node);
            const show_photo = texture => refresh_node_photo(node, material, texture);
            const keep_fallback = () => refresh_node_photo(node, material);
            if (load_mobile_photo) load_mobile_photo(url).then(show_photo, keep_fallback);
            else new THREE.TextureLoader().load(url, show_photo, undefined, keep_fallback);
        }

        graph_node_label(node, graph_label_visible(node), sprite);
        sprite.center.set(0.5, -0.1);
        return sprite;
    }

    const presentation_viewer = !trust_graph_route && !embedded_group && !service_mode && auth_data && (auth_data.user_id != null || auth_data.user_uuid) ? {
        id: auth_data.user_id ?? auth_data.user_uuid, uuid: auth_data.user_uuid,
        first_name: 'Вы', photo: '', tree_links: [], parents: {}, presentationOnly: true,
    } : null;
    let data = { nodes: presentation_viewer ? mergeGraphNodes([], [], presentation_viewer) : [], links: [] };
    const confirmed_links = [];
    const graph_load_controller = new AbortController();
    window.addEventListener('pagehide', () => graph_load_controller.abort(), { once: true });
    let node_current = {};
    let hovered_node = null;
    let last_click_node_time = 0;
    const menu__title_span = document.querySelector(".menu__title-span");
    const menu_wrapper = document.querySelector(".menu-wrapper");
    const menu__btns = document.querySelector(".menu__btns");
    const service_context_node = document.querySelector('#service-offer-context');
    const trust_path_button = document.querySelector('#show-trust-path-button');
    const graph_search_input = document.querySelector('#graph-search-input');
    const graph_search_toggle = document.querySelector('#graph-search-toggle');
    const graph_search_body = document.querySelector('#graph-search-body');
    const graph_search_results_node = document.querySelector('#graph-search-results');
    const graph_search_status = document.querySelector('#graph-search-status');
    const graph_search_clear = document.querySelector('#graph-search-clear');
    let graph_search_results = [];
    let graph_search_selected = null;
    let service_offer_context = null;
    let service_reader = null;
    let graph_mounted = false;
    let service_denied = false;
    const highlighted_trust_path_links = new Set();
    let trust_path_links = [];
    let trust_path_timer = null;

    function clear_service_selection() {
        clearScopedServiceSelection({
            nodeCurrent: node_current,
            showNodeDetail: show_node_detail,
            setNodeCurrent: value => { node_current = value; },
            setHoveredNode: value => { hovered_node = value; },
            menuWrapper: menu_wrapper,
            menuTitleSpan: menu__title_span,
        });
    }

    function clear_service_graph() {
        service_denied = true;
        clearScopedServiceGraph({
            clearSelection: clear_service_selection,
            setServiceOfferContext: value => { service_offer_context = value; },
            serviceContextNode: service_context_node,
            setData: value => { data = { ...value, nodes: typeof presentation_viewer !== 'undefined' && presentation_viewer ? mergeGraphNodes([], [], presentation_viewer) : [], links: [] }; },
            graphMounted: () => graph_mounted,
            setGraphData: set_graph_data,
            trustPathButton: trust_path_button,
            document,
        });
    }

    function apply_service_graph(scoped) {
        service_denied = false;
        clear_graph_search();
        const selected_id = node_current && node_current.id;
        service_offer_context = scoped.offer;
        service_context_node.textContent = [scoped.offer.title, scoped.offer.address].filter(Boolean).join(' · ') ||
            'Участники офера';
        service_context_node.hidden = false;
        document.title = service_context_node.textContent + ' · Благо Рода';
        data = { ...data, nodes: mergeGraphNodes([], scoped.nodes, presentation_viewer), links: scoped.links };
        if (!graph_mounted) return;
        if (selected_id !== undefined) {
            const updated = data.nodes.find(node => String(node.id) === String(selected_id));
            if (updated) show_popup(updated);
            else clear_service_selection();
        }
        set_graph_data(data);
        trust_path_button.hidden = true;
    }

    function update_trust_path_visibility() {
        if (service_mode) {
            trust_path_button.hidden = true;
            trust_path_button.disabled = true;
            return;
        }
        trust_path_links = parm_user_trusts ? allTrustPathLinks(
            data.nodes, data.links, viewer_uuid, data.root_node && data.root_node.uuid,
        ) : [];
        const viewer_loaded = data.nodes.some(node => node.uuid === viewer_uuid);
        viewer_node = data.nodes.find(node => node.uuid === viewer_uuid) || null;
        trust_path_button.hidden = !parm_user_trusts || !viewer_loaded || trust_path_links.length === 0;
        trust_path_button.setAttribute('aria-pressed', viewer_anchor_active ? 'true' : 'false');
    }

    function release_viewer_anchor() {
        viewer_anchor_active = false;
        viewer_anchor_distance = null;
        trust_path_button.setAttribute('aria-pressed', 'false');
        if (viewer_node) {
            delete viewer_node.fx;
            delete viewer_node.fy;
            delete viewer_node.fz;
        }
        render_lifecycle.resume();
        Graph.d3ReheatSimulation();
    }

    function reset_graph_view() {
        clear_trust_path_highlight();
        release_viewer_anchor();
        if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) Graph.zoomToFit(0, 20);
        else Graph.zoomToFit(750, 20);
    }

    function clear_trust_path_highlight() {
        clearInterval(trust_path_timer);
        trust_path_timer = null;
        highlighted_trust_path_links.clear();
        Graph.refresh();
    }

    function show_trust_path() {
        clear_trust_path_highlight();
        if (!trust_path_links.length) return;
        if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
            trust_path_links.forEach(link => highlighted_trust_path_links.add(link));
            Graph.refresh();
            return;
        }
        let index = 0;
        const reveal_next = () => {
            if (index === trust_path_links.length) {
                clearInterval(trust_path_timer);
                trust_path_timer = null;
                return;
            }
            highlighted_trust_path_links.add(trust_path_links[index++]);
            Graph.refresh();
        };
        reveal_next();
        trust_path_timer = setInterval(
            reveal_next,
            180,
        );
    }

    function toggle_trust_path() {
        if (service_mode) return;
        if (viewer_anchor_active) {
            clear_trust_path_highlight();
            release_viewer_anchor();
            return;
        }
        viewer_anchor_active = true;
        viewer_anchor_distance = null;
        trust_path_button.setAttribute('aria-pressed', 'true');
        render_lifecycle.resume();
        if (refresh_viewer_anchor) refresh_viewer_anchor();
        show_trust_path();
    }

    function show_node_detail(node, show = true) {
        if (network_view || !node?.__threeObj) return;
        const label = graph_node_label(node, show || graph_label_visible(node));
        if (!label) return;
        if (label.text !== node.first_name) label.text = node.first_name;
        const color = node.__searchHighlight ? '#713f12' : node_text_color(node, 'rgba');
        if (label.color !== color) label.color = color;
        if (node.__searchHighlight && label.textHeight < 0.28) label.textHeight = 0.28;
    }

    function select_node(node) {
        const previous_node = node_current;
        node_current = node;
        if (previous_node !== node && previous_node !== hovered_node) show_node_detail(previous_node, false);
        show_node_detail(node, true);
    }

    function find_loaded_nodes(nodes, query) {
        const needle = String(query || '').trim().toLowerCase();
        if (!needle) return [];
        return nodes.filter(node => [node.first_name, node.name, node.username, node.alias, node.aliases, node.name_aliases]
            .flatMap(value => Array.isArray(value) ? value : [value])
            .some(value => typeof value === 'string' && value.toLowerCase().includes(needle)))
            .slice(0, 10);
    }

    function set_graph_search_highlight(node, selected) {
        if (network_nodes) {
            network_nodes.highlight(node, selected);
            return;
        }
        if (!node?.__threeObj) return;
        const sprite = node.__threeObj;
        const label = node.__labelObj || (selected && graph_node_label(node, true));
        if (!label) return;
        if (selected) {
            if (!node.__searchHighlight) node.__searchHighlight = {
                color: sprite.material.color.getHex(), labelColor: label.color,
                textHeight: label.textHeight, visible: label.visible,
            };
            sprite.material.color.set('#facc15');
            label.color = '#713f12';
            label.textHeight = Math.max(label.textHeight, 0.28);
            label.visible = true;
        } else if (node.__searchHighlight) {
            const original = node.__searchHighlight;
            sprite.material.color.setHex(original.color);
            label.color = original.labelColor;
            label.textHeight = original.textHeight;
            delete node.__searchHighlight;
            label.visible = mobile_trust_graph ? graph_label_visible(node) : original.visible;
        }
    }

    function clear_graph_search() {
        set_graph_search_highlight(graph_search_selected, false);
        graph_search_selected = null;
        graph_search_results = [];
        graph_search_input.value = '';
        graph_search_results_node.replaceChildren();
        graph_search_status.textContent = '';
        graph_search_input.setAttribute('aria-expanded', 'false');
        graph_search_clear.hidden = true;
    }

    function set_graph_search_open(open) {
        graph_search_body.hidden = !open;
        graph_search_toggle.setAttribute('aria-expanded', String(open));
        graph_search_toggle.setAttribute('aria-label', open ? 'Закрыть поиск' : 'Открыть поиск');
        graph_search_toggle.textContent = open ? '×' : '🔍';
        if (open) graph_search_input.focus();
        else {
            clear_graph_search();
            graph_search_toggle.focus();
        }
    }

    function select_graph_search_result(node) {
        const visible_nodes = Graph.graphData().nodes;
        if (!visible_nodes.includes(node)) return;
        set_graph_search_highlight(graph_search_selected, false);
        graph_search_selected = node;
        set_graph_search_highlight(node, true);
        if ([node.x, node.y, node.z].every(Number.isFinite)) {
            Graph.cameraPosition(
                { x: node.x, y: node.y, z: node.z + 100 },
                { x: node.x, y: node.y, z: node.z },
                750,
            );
        }
        render_lifecycle.resume();
        render_graph_search_results();
    }

    function render_graph_search_results() {
        const query = graph_search_input.value.trim();
        graph_search_results_node.replaceChildren();
        graph_search_status.textContent = '';
        graph_search_clear.hidden = !query;
        if (!query) {
            clear_graph_search();
            return;
        }
        graph_search_results = find_loaded_nodes(Graph.graphData().nodes, query);
        if (!graph_search_results.length) graph_search_status.textContent = graph_loading_active
            ? 'Загрузка продолжается…' : 'Не найдено среди загруженных';
        for (const node of graph_search_results) {
            const option = document.createElement('button');
            const name = node.first_name || node.name || node.username || String(node.id);
            option.type = 'button';
            option.setAttribute('role', 'option');
            option.setAttribute('aria-selected', String(node === graph_search_selected));
            option.textContent = `${name} · ${node.username || node.id}`;
            option.addEventListener('click', () => select_graph_search_result(node));
            graph_search_results_node.append(option);
        }
        graph_search_input.setAttribute('aria-expanded', 'true');
    }

    function is_double_clicked() {
        /*
            Если при тапе на узел задержал палец или на ПК нечаянно double click,
            а под узлом кнопка, то последующий тап (клик) приведет к срабатыванию
            кнопки, а это надо избежать.
            Функция вызывается в начале каждого обработчика клика на кнопку
        */
        const t = new Date().getTime();
        return t - last_click_node_time < 500;
    }

    async function show_popup(node) {
        menu__btns.classList.remove('display--none');
        menu__btns.classList.remove('text-align--center');
        select_node(node);
        if (node.uuid) {
            menu__title_span.textContent =
                ('first_name_orig' in node) ? node.first_name_orig : node.first_name;
            menu_wrapper.classList.add("menu-wrapper--active");
            if (service_mode) {
                const role = node.presentationOnly ? 'Вы · вне списка участников' : node.is_executor ? 'Исполнитель' : 'Подтверждённый участник';
                const gender = node.gender === 'm' ? 'Мужчина' : node.gender === 'f' ? 'Женщина' : 'Пол не указан';
                menu__title_span.textContent = `${node.first_name} · ${role} · ${gender}`;
                menu__btns.classList.add('display--none');
                return;
            }
            if (node.presentationOnly) {
                menu__title_span.textContent = 'Вы · вне списка участников';
                menu__btns.classList.add('display--none');
                return;
            }
            if (parm_user_genesis_tree) {
                const btn_collapse = document.querySelector(".btn--collapse");
                const btn_goto_gen = document.querySelector(".btn--goto-gen");
                const what = expand_collapse_sign(node);
                if (what == c_expanded || what == c_collapsed) {
                    document.querySelector(".btn--collapse--caption").textContent =
                        node.collapsed ? 'Развернуть' : 'Свернуть';
                    btn_collapse.classList.remove("display--none");
                } else {
                    btn_collapse.classList.add("display--none");
                }
                btn_goto_gen.classList.remove("display--none")
                const add_relatives_br = document.querySelector(".add--relatives-br");
                const btn_parents = document.querySelector(".btn--parents");
                const btn_child = document.querySelector(".btn--child");
                const btn_brosis = document.querySelector(".btn--brosis");
                add_relatives_br.classList.add("display--none");
                btn_parents.classList.add("display--none");
                btn_child.classList.add("display--none");
                btn_brosis.classList.add("display--none");
                if (node.is_my) {
                    let his_her = 'Его (её)';
                    let show_brosis = false;
                    if (node.gender) { his_her = (node.gender == 'm') ? 'Его' : 'Её'; }
                    document.querySelector(".his-her-span").textContent = his_her;
                    add_relatives_br.classList.remove("display--none");
                    if ('parents' in node) {
                        let btn_parents_caption = '';
                        if (!node.parents.father && node.parents.mother) {
                            btn_parents_caption = 'Папа';
                            show_brosis = true;
                        } else if (node.parents.father && !node.parents.mother) {
                            btn_parents_caption = 'Мама';
                            show_brosis = true;
                        } else if (!node.parents.father && !node.parents.mother) {
                            btn_parents_caption = 'Папа/Мама';
                        } else /* if (node.parents.father && node.parents.mother) */ {
                            show_brosis = true;
                        }
                        if (btn_parents_caption) {
                            document.querySelector(".btn--parents--caption").textContent = btn_parents_caption;
                            btn_parents.classList.remove("display--none");
                        }
                        if (show_brosis) {
                            btn_brosis.classList.remove("display--none");
                        }
                    }
                    if (node.gender) {
                        btn_child.classList.remove("display--none");
                    }
                    document.querySelector(".add--relatives-close").classList.remove("display--none");
                }
            } else if (parm_user_trusts || parm_dover || parm_tg_group_chat_id || parm_user_trust_path) {
                menu__btns.classList.add('text-align--center');
                const buttons = ['#id_btn_profile'];
                const btn_trust_wrap = document.querySelector(".btn--trust--wrap");
                const btn_trust_caption = document.querySelector(".btn--trust--caption");
                if (!auth_data || auth_data && auth_data.user_uuid != node.uuid) {
                    btn_trust_caption.innerHTML = '&nbsp;&nbsp;Доверие&nbsp;&nbsp;';
                    $('input[name=trust-or-thank]').val('trust');
                    if (auth_data) {
                        // Доверяю или уже благодарю
                        const api_response = await api_request(
                            api_url + '/api/user/relations/', {
                                method: 'GET',
                                auth_token: auth_data.auth_token,
                                params: {
                                    user_id_from: auth_data.user_uuid,
                                    user_id_to: node.uuid,
                                }
                            }
                        );
                        if (api_response.ok && api_response.data.from_to.attitude == attitudes.trust) {
                            btn_trust_caption.innerHTML = 'Благодарю';
                            $('input[name=trust-or-thank]').val('thank');
                        }
                    }
                    btn_trust_wrap.classList.remove("display--none");
                    buttons.push('#id_btn_trust');
                } else {
                    btn_trust_wrap.classList.add("display--none");
                }
                document.querySelector(".btn--goto-trust--wrap").classList.remove("display--none");
                buttons.push('#id_btn_trust_goto');
                // Если это внизу делать, то будет красиво, все кнопки
                // одной ширины. Но раз установив css('width'), как его
                // сбросить, проблема, а после Доверие Благодарить не влезает.
                // Посему &nbsp; в заголоке Доверие и слово Благодарю, а не Благодарить
                //
                let max_width = 0;
                for (const id of buttons) {
                    let width = $(id).css('width');
                    width = parseFloat(width.replace('px', ''));
                    if (isNaN(width)) { max_width = 0; break}
                    if (width > max_width) max_width = width;
                }
                if (max_width) {
                    for (const id of buttons) $(id).css('width', max_width);
                }
            }
        }
    }

    const graph_container = $('#3d-graph')[0];
    let render_lifecycle = null;
    function refresh_mobile_labels() {
        const camera = Graph.camera();
        const distance = camera.position.distanceTo(Graph.controls().target);
        const view_height = 2 * distance * Math.tan(THREE.MathUtils.degToRad(camera.fov / 2)) / camera.zoom;
        const visible = node_label_height * DEFAULT_NODE_SIZE * Graph.height() >= 8 * view_height;
        if (mobile_labels_visible === visible) return;
        mobile_labels_visible = visible;
        for (const node of Graph.graphData().nodes) {
            graph_node_label(node, graph_label_visible(node));
        }
    }

    function fit_graph_viewport() {
        if (!Graph) return;
        const viewport = window.visualViewport;
        const viewport_bottom = viewport
            ? viewport.offsetTop + viewport.height
            : window.innerHeight || document.documentElement.clientHeight;
        const top = Math.max(0, graph_container.getBoundingClientRect().top);
        const width = Math.max(1, Math.floor(viewport ? viewport.width : window.innerWidth || graph_container.clientWidth));
        const height = Math.max(1, Math.floor(viewport_bottom - top));
        Graph.width(width).height(height);
        if (mobile_trust_graph) {
            refresh_mobile_labels();
            render_lifecycle.resume();
        }
    }
    function fit_network_sphere(radius) {
        if (!radius) return;
        const camera = Graph.camera();
        const vertical = THREE.MathUtils.degToRad(camera.getEffectiveFOV() / 2);
        const horizontal = Math.atan(Math.tan(vertical) * Graph.width() / Graph.height());
        const distance = (radius + 20) / Math.sin(Math.min(vertical, horizontal));
        Graph.cameraPosition(camera.position.clone().setLength(distance), { x: 0, y: 0, z: 0 }, 0);
    }
    function syncGraphDragObjects(controls, nodes) {
        controls.objects = nodes.map(node => node.__threeObj).filter(Boolean);
    }
    function bindGraphPointerGate(element, orbit, drag, finishDrag) {
        const pointers = new Map();
        let suppressClick = false;
        const down = event => {
            if (!pointers.size) suppressClick = false;
            pointers.set(event.pointerId, [event.clientX, event.clientY]);
            if (event.pointerType === 'mouse' && event.button !== 0) drag.enabled = false;
            if (pointers.size > 1) {
                suppressClick = true;
                element.dispatchEvent(new PointerEvent('pointerleave'));
                drag.enabled = false;
                finishDrag();
                if ('enableRotate' in orbit) orbit.enableRotate = orbit.enablePan = orbit.enableZoom = true;
            }
        };
        const move = event => {
            const origin = pointers.get(event.pointerId);
            if (origin && Math.hypot(event.clientX - origin[0], event.clientY - origin[1]) > 4) suppressClick = true;
        };
        const end = event => {
            if (event.type === 'lostpointercapture' && !pointers.has(event.pointerId)) return;
            if (event.type !== 'pointerup') {
                suppressClick = true;
                element.dispatchEvent(new PointerEvent('pointerleave'));
                finishDrag();
            }
            pointers.delete(event.pointerId);
            if (!pointers.size) {
                drag.enabled = true;
            }
        };
        element.addEventListener('pointerdown', down, true);
        element.addEventListener('pointermove', move, true);
        for (const type of ['pointerup', 'pointercancel', 'lostpointercapture']) element.addEventListener(type, end, true);
        return { consumeClick() { return suppressClick || pointers.size > 1; }, dispose() {
            element.removeEventListener('pointerdown', down, true);
            element.removeEventListener('pointermove', move, true);
            for (const type of ['pointerup', 'pointercancel', 'lostpointercapture']) element.removeEventListener(type, end, true);
        }};
    }
    let pointer_gate = null;
    let drag_controls = null;
    let drag_objects_dirty = false;
    let active_node_drag = null;
    const set_graph_data = (graphData, incremental = false) => {
        if (!incremental) clear_graph_search();
        if (render_lifecycle) render_lifecycle.resume();
        if (!incremental && active_node_drag) {
            drag_controls.domElement.dispatchEvent(new PointerEvent('pointerleave'));
        }
        const viewer_present = !presentation_viewer || (graphData === data && data.nodes.some(node =>
            String(node.id) === String(presentation_viewer.id) || (presentation_viewer.uuid && node.uuid === presentation_viewer.uuid)));
        data = { ...graphData, nodes: graphData === data && viewer_present ? data.nodes : mergeGraphNodes(incremental || graphData === data ? data.nodes : [], graphData.nodes || [], presentation_viewer) };
        if (!incremental && confirmed_links.length) data.links = mergeGraphLinks(confirmed_links, data.links || [], data.nodes);
        graphData = data;
        network_nodes?.update(graphData);
        Graph.graphData(graphData);
        drag_objects_dirty = true;
    };
    Graph = ForceGraph3D({ controlType: trackball_controls ? 'trackball' : 'orbit' })
        .enableNodeDrag(false)
        .nodeThreeObject(node => node_draw(node))
        .nodePositionUpdate((nodeObject, coords, node) => anchor_viewer_node(nodeObject, node))
        // Если не дерево родства: если есть и родственная связь, и доверие, и если задано
        // искать родственные связи, то показываем стрелку цвета родственной связи.
        // В дереве родства своя цветовая гамма для оконченых узлов

        .linkColor(link => network_view ? networkLinkColor(link) :
            highlighted_trust_path_links.has(link) ? '#00bfff' : link_color(link, 'rgb'))
        .linkWidth(link => network_view ? 0.55 : highlighted_trust_path_links.has(link) ? 3 : 1)
        .linkOpacity(0.8)
        .linkCurvature(link => viewer_anchor_active && is_viewer_link(link) ? 0 : 0.25)
        .backgroundColor("#FFFFFF")
        .nodeLabel(network_view ? () => '' : 'first_name')
        .nodeVal(network_view ? () => 1 : 'val')
        .nodeRelSize(network_view ? networkNodeRadius : 4)
        .onNodeHover(node => {
            const previous_node = hovered_node;
            hovered_node = node;
            if (previous_node && previous_node !== node_current) show_node_detail(previous_node, false);
            show_node_detail(node, true);
            let cursor = null;
            if (parm_user_genesis_tree) {
                if (node) {
                    const what = expand_collapse_sign(node);
                    if   (what == c_nfa)                cursor = null;
                    else /* c_collapsed или expanded */ cursor = 'pointer';
                }
            }
            graph_container.style.cursor = cursor;
        })
        .onNodeClick(async function(node) {
            if (pointer_gate?.consumeClick()) return;
            last_click_node_time = new Date().getTime();
            // if (parm_user_genesis_tree) {
            //     if (node.is_my) {
            //         await show_popup(node);
            //     } else {
            //         await collapse_expand(node);
            //     }
            // } else {
                    await show_popup(node);
            // }
        })
        .onNodeRightClick(async function(node) {
            await show_popup(node);
        })
        .linkDirectionalArrowLength(network_view ? 7 : 10)
        .linkDirectionalArrowRelPos(1)
        .linkDirectionalArrowColor(link => network_view ? networkLinkColor(link) :
            highlighted_trust_path_links.has(link) ? '#00bfff' : link_color(link, 'rgba'))
    ;
    const ROD_LINK_DISTANCE = 195;
    Graph.d3Force('link').distance(parm_user_genesis_tree ? ROD_LINK_DISTANCE : 195);

    async function collapse_expand(node, refresh=true) {
        if (service_mode) return;
        if (!node) return;
        if ('lateral_links' in node) {
            if(node.lateral_links.length > 0) {
                if (node.collapsed) {
                    node.tree_links = node.lateral_links.concat(node.tree_links);
                } else {
                    for (let i = 0; i < node.lateral_links.length; i++) node.tree_links.shift();
                }
            }
        }
        if (node.tree_links.length) {
            node.collapsed = !node.collapsed;

            if (!node.collapsed && !node.complete) {
                // подчитываем из базы по путям от node.tree_links t_target's
                // сначала fool proof
                if ('lateral_links' in node && node.lateral_links.length == 0) {
                    node.complete = true;
                }
                if (!('lateral_links' in node) && node.tree_links.length == 0) {
                    node.complete = true;
                }
                if (!node.complete) {
                    const from_where = 'lateral_links' in node ? node.lateral_links : node.tree_links;
                    const sources_by_id = {};
                    for (let i = 0; i < from_where.length; i++) {
                        const id = from_where[i].t_target;
                        // Не идет ли от того id к этому ноду связь
                        let found = false;
                        for (let i = 0; i < nodes_by_id[id].tree_links.length; i++) {
                            if (nodes_by_id[id].tree_links[i].t_target == node.id) {
                                found = true;
                                break;
                            }
                        }
                        if (!found && !nodes_by_id[id].complete) {
                            sources_by_id[id] = {
                                up: nodes_by_id[id].up,
                                down: nodes_by_id[id].down,
                            };
                        }
                    }
                    if (Object.keys(sources_by_id).length != 0) {
                        graph_container.style.cursor = 'wait';
                        const api_response = await api_request(
                            api_url + '/api/profile_genesis/', {
                                method: 'POST',
                                auth_token: auth_data ? auth_data.auth_token : null,
                                json: {
                                    fan_source: {
                                        nodes:  [node.id],
                                        sources_by_id: sources_by_id
                                    }
                                }
                            }
                        );
                        if (api_response.ok) {
                            node.complete = true;
                            for (const [id, node_] of Object.entries(api_response.data.targets_by_id)) {
                                if ('id' in node_) {
                                    // Следующие после запрошенных в sources_by_id
                                    if (!(id in nodes_by_id)) {
                                        nodes_by_id[id] = node_;
                                        nodes_by_id[id].first_name_orig = nodes_by_id[id].first_name;
                                    }
                                } else {
                                    // Запрошенные в sources_by_id. В targets_by_id все их связи,
                                    // включая лишние
                                    if (id in nodes_by_id) {
                                        nodes_by_id[id].parents = node_.parents;
                                        let tree_links = [];
                                        // По каждой связи: нет ли "взаимной", например,
                                        // у сына нешли связь на маму, а у мамы уже есть связь на него
                                        for (let i = 0; i < node_.tree_links.length; i++) {
                                            let t_source = node_.tree_links[i].t_source;
                                            let t_target = node_.tree_links[i].t_target;
                                            let found = false;
                                            if (t_target in nodes_by_id) {
                                                for (let j = 0; j < nodes_by_id[t_target].tree_links.length; j++) {
                                                    let link = nodes_by_id[t_target].tree_links[j];
                                                    if (link.t_source == t_target && link.t_target == t_source) {
                                                        found = true;
                                                        break;
                                                    }
                                                }
                                            }
                                            if (!found) tree_links.push(node_.tree_links[i]);
                                        }
                                        nodes_by_id[id].tree_links = tree_links;
                                        nodes_by_id[id].complete = tree_links.length == 0 ? true : false;
                                    }
                                }
                            }
                        }
                        graph_container.style.cursor = null;
                    } else { node.complete = true;}
                }
            }

            if (refresh) {
                //  node_draw(node):
                //      иначе не перерисовывается фио со значком +/-, точнее значок
                //      особенно при сворачивании узла!
                //  https://github.com/vasturiano/3d-force-graph/issues/61#issuecomment-901611382
                //
                show_node_detail(node, node === node_current || node === hovered_node);
                set_graph_data(get_pruned_tree());
            }
        }
    }

    async function make_trust_operation() {
        if (service_mode) return;
        menu_wrapper.classList.remove("menu-wrapper--active");
        const operation = $('input[name=trust-or-thank]').val();
        if (!(operation in trust_operations)) return;
        const target_node = node_current;
        const d_op = trust_operations[operation];
        if (!auth_data && target_node.uuid && data.bot_username) {
            window.location.href =
                `https://t.me/${data.bot_username}?start=${d_op.start_prefix}-${target_node.username}`;
            return;
        }
        if (auth_data && target_node.uuid && auth_data.user_uuid != target_node.uuid) {
            graph_container.style.cursor = 'wait';
            const api_response = await api_request(
                api_url + '/api/addoperation', {
                    method: 'POST',
                    auth_token: auth_data.auth_token,
                    json: {
                        operation_type_id: d_op.op,
                        user_id_from: auth_data.user_uuid,
                        user_id_to: target_node.uuid,
                    }
                }
            );
            if (
                api_response.ok ||
                api_response.status == 400 && api_response.data.code && api_response.data.code == 'already'
            ) {
                if (embedded_group) {
                    window.parent.postMessage({ type: 'group-graph-changed' }, window.location.origin);
                    graph_container.style.cursor = null;
                    return;
                }
                // Найти связи, идущие от авторизованного и выполнить необходимое
                let i_found = -1;
                for (let i = 0; i < data.links.length; i++) {
                    const link = data.links[i];
                    const source_id = ((typeof link.source) === 'object') ? link.source.id : link.source;
                    const target_id = ((typeof link.target) === 'object') ? link.target.id : link.target;
                    if (source_id != auth_data.user_id || target_id != target_node.id) continue;
                    if (operation == 'trust') {
                        link.attitude = attitudes.trust;
                    } else if (operation == 'thank') {
                        link.thanks_count = api_response.data.currentstate.thanks_count;
                    }
                    i_found = i;
                    break;
                }
        if (i_found == -1) {
                    // не найден link
                    data.links.push({
                        source: auth_data.user_id,
                        target: target_node.id,
                        // може получить !ok && status == 400 && already только по операции trust
                        attitude: api_response.ok ? api_response.data.currentstate.attitude : attitudes.trust,
                    });
                } else {
                    // найден link. Был знаком, стало доверие?
                    if (operation == 'trust') {
                        data.links[i_found].attitude = attitudes.trust;
                    }
                }
                if (operation === 'trust' || operation === 'thank') {
                    const confirmed = data.links.find(link => link.source == auth_data.user_id && link.target == target_node.id) ||
                        data.links.find(link => link.source && typeof link.source === 'object' && link.source.id == auth_data.user_id && link.target && typeof link.target === 'object' && link.target.id == target_node.id);
                    if (confirmed && api_response.ok) {
                        confirmed.attitude = api_response.data.currentstate.attitude;
                        confirmed.thanks_count = api_response.data.currentstate.thanks_count;
                    }
                    if (confirmed && !confirmed_links.includes(confirmed)) confirmed_links.push(confirmed);
                }
                if (i_found === -1 && network_layout === 'space') apply_network_layout(network_layout, data.links);
                set_graph_data(data, true);
                graph_container.style.cursor = null;
            } else {
                graph_container.style.cursor = null;
                alert('Ошибка доступа к системе')
            }
        }
    }

    document.querySelector(".menu__close-wrap").addEventListener("click", function() {
        if (service_mode) clear_service_selection();
        else menu_wrapper.classList.remove("menu-wrapper--active");
    });
    document.querySelector(".btn--add--relatives--close").addEventListener("click", function() {
        menu_wrapper.classList.remove("menu-wrapper--active")
    });
    document.querySelector(".btn--profile").addEventListener("click", function() {
        if (service_mode) return;
        if (is_double_clicked()) return;
        menu_wrapper.classList.remove("menu-wrapper--active");
        if (node_current.username && data.bot_username) {
            window.location.href = "https://t.me/" + data.bot_username + '?start=' + node_current.username;
        }
    });
    document.querySelector(".btn--trust").addEventListener("click", async function() {
        if (service_mode) return;
        if (is_double_clicked()) return;
        await make_trust_operation();
    });
    document.querySelector(".btn--collapse").addEventListener("click", async function() {
        if (service_mode) return;
        if (is_double_clicked()) return;
        menu_wrapper.classList.remove("menu-wrapper--active");
        await collapse_expand(node_current);
    });
    document.querySelector(".btn--goto-trust").addEventListener("click", function() {
        if (service_mode) return;
        if (is_double_clicked()) return;
        menu_wrapper.classList.remove("menu-wrapper--active");
        if (node_current.username) {
            graph_history.navigate(parm_user_trusts_name, node_current.username);
        }
    });
    document.querySelector(".btn--goto-gen").addEventListener("click", function() {
        if (service_mode) return;
        if (is_double_clicked()) return;
        menu_wrapper.classList.remove("menu-wrapper--active");
        if (node_current.username) {
            graph_history.navigate(parm_user_genesis_name, node_current.username);
        }
    });

    document.querySelector(".btn--parents").addEventListener("click", function() {
        if (service_mode) return;
        if (is_double_clicked()) return;
        menu_wrapper.classList.remove("menu-wrapper--active");
        const node = node_current;
        if (node.parents.father && node.parents.mother) return;
        $('#id_caption_relative_m').html('Папа');
        $('#id_caption_relative_f').html('Мама');
        let whom = 'родитель';
        if (node.parents.father && !node.parents.mother) {
            whom = 'мама';
            $('#id_p_relative_m').css("display", "none");
            $('#id_p_relative_f').css("display", "block");
            $("input:radio[name=parent_gender][value='f']").prop('checked',true);
        } else if (!node.parents.father && node.parents.mother) {
            whom = 'папа';
            $('#id_p_relative_f').css("display", "none");
            $('#id_p_relative_m').css("display", "block");
            $("input:radio[name=parent_gender][value='m']").prop('checked',true);
        } else /* if (!node.parents.father && !node.parents.mother) */{
            $('#id_p_relative_f').css("display", "block");
            $('#id_p_relative_m').css("display", "block");
            $("input:radio[name=parent_gender][value='m']").prop('checked',true);
        }
        $('#id_form_parent_caption').html(
            `Создать <span style="color:red;">новый</big> профиль: ${whom} для <span style="color:blue;">${node.first_name_orig}<span/>`
        );
        $('input[name=parent_name]').val('');
        $('input[name=parent_dob]').val('');
        $('input[name=parent_dod]').val('');
        $('textarea[name=parent_comment]').val('');
        $('input[name=parent_what]').val('parent');
        $("#id_form_parent_btn_ok").attr('disabled', true);
        $('#id_form_parent_wrap').css("display", "block");
    });

    document.querySelector(".btn--child").addEventListener("click", function() {
        if (service_mode) return;
        if (is_double_clicked()) return;
        menu_wrapper.classList.remove("menu-wrapper--active");
        const node = node_current;
        $('#id_caption_relative_m').html('Сын');
        $('#id_caption_relative_f').html('Дочь');
        $('#id_p_relative_m').css("display", "block");
        $('#id_p_relative_f').css("display", "block");
        $("input:radio[name=parent_gender][value='m']").prop('checked',true);
        $('#id_form_parent_caption').html(
            `Создать <big style="color:red;">новый</big> профиль: сын или дочь для <span style="color:blue;">${node.first_name_orig}<span/>`
        );
        $('input[name=parent_name]').val('');
        $('input[name=parent_dob]').val('');
        $('input[name=parent_dod]').val('');
        $('textarea[name=parent_comment]').val('');
        $('input[name=parent_what]').val('child');
        $("#id_form_parent_btn_ok").attr('disabled', true);
        $('#id_form_parent_wrap').css("display", "block");
    });

    document.querySelector(".btn--brosis").addEventListener("click", function() {
        if (service_mode) return;
        if (is_double_clicked()) return;
        menu_wrapper.classList.remove("menu-wrapper--active");
        const node = node_current;
        if (!('parents' in node)) return;
        $('#id_caption_relative_m').html('Брат');
        $('#id_caption_relative_f').html('Сестра');
        if (!node.parents.father && !node.parents.mother) return;
        $('#id_p_relative_f').css("display", "block");
        $('#id_p_relative_m').css("display", "block");
        $("input:radio[name=parent_gender][value='m']").prop('checked',true);
        $('#id_form_parent_caption').html(
            `Создать <big style="color:red;">новый</big> профиль: Брат или сестра для <span style="color:blue;">${node.first_name_orig}<span/>`
        );
        $('input[name=parent_name]').val('');
        $('input[name=parent_dob]').val('');
        $('input[name=parent_dod]').val('');
        $('textarea[name=parent_comment]').val('');
        $('input[name=parent_what]').val('brosis');
        $("#id_form_parent_btn_ok").attr('disabled', true);
        $('#id_form_parent_wrap').css("display", "block");
    });

    $('.f-modal-close').click(function() {
        $('#id_form_parent_wrap').css("display", "none");
    });

    $('#id_form_parent_btn_cancel').click(function() {
        $('#id_form_parent_wrap').css("display", "none");
    });


    $('#id_form_parent_btn_ok').click(async function() {
        if (service_mode) return;
        if (!auth_data) return;
        const node = node_current;
        const first_name = $('input[name=parent_name]').val().trim();
        if (first_name.length < 5) return;
        const what = $('input[name=parent_what]').val();
        const gender = $('input[name=parent_gender]:checked').val();
        const dob = $('input[name=parent_dob]').val();
        const dod = $('input[name=parent_dod]').val();
        const comment = $('textarea[name=parent_comment]').val();

        let link_id = node.id;
        let link_relation = '';
        if  (what == 'parent' && gender == 'm') {
            link_relation = 'new_is_father';
        } else if (what == 'parent' && gender == 'f') {
            link_relation = 'new_is_mother';
        } else if (what == 'child' && !node.gender) {
            alert(`${node.first_name}: Не задан пол!`);
            return;
        } else if (what == 'child' && node.gender == 'm') {
            link_relation = 'link_is_father';
        } else if (what == 'child' && node.gender == 'f') {
            link_relation = 'link_is_mother';
        } else if (what == 'brosis') {
            if (node.parents.father && node.parents.mother) {
                link_id = node.parents.father;
                link_relation = 'link_is_father';
                // маму потОм!
            } else if (!node.parents.father && node.parents.mother) {
                link_id = node.parents.mother;
                link_relation = 'link_is_mother';
            }  else if (node.parents.father && !node.parents.mother) {
                link_id = node.parents.father;
                link_relation = 'link_is_father';
            }
        }
        if (!link_relation) {
            alert("Ошибка! Какой-то вариант родственной связи не учтён. Ивините.");
            return;
        }
        for (const id in nodes_by_id) {
            if (nodes_by_id[id].first_name_orig.toLowerCase() == first_name.toLowerCase()) {
                alert("Есть уже человек с таким ФИО в родственном дереве. Вы наверняка ошиблись!");
                return;
            }
        }
        graph_container.style.cursor = 'wait';
        const url = new URL(api_url + '/api/profile');
        url.searchParams.set('uuid_owner', auth_data.user_uuid);
        url.searchParams.set('name_iexact', first_name);
        let api_response = await api_request(url, {auth_token: auth_data.auth_token});
        if (api_response.ok  && api_response.data.length) {
            graph_container.style.cursor = null;
            alert("Есть уже человек с таким ФИО среди Ваших собственных профилей. Вы наверняка ошиблись!");
            return;
        }
        api_response = await api_request(api_url + '/api/profile/', {
            method: 'POST',
            auth_token: auth_data.auth_token,
            form_data: {
                first_name: first_name,
                link_relation: link_relation,
                link_id: link_id,
                gender: gender,
                dob: dob,
                dod: dod,
                comment: comment,
                fmt: '3d-force-graph',
        }});
        if (api_alert(api_response)) {
            graph_container.style.cursor = null;
            return;
        }

        // нового родственника получили. Сформируем узел
        //
        let node_new = { ...api_response.data };
        node_new.tree_links = [];
        node_new.parents = {};
        if (what == 'parent' && gender == 'f') {
            node.parents.mother = node_new.id;
        } else if (what == 'parent' && gender == 'm') {
            node.parents.father = node_new.id;
        } else if (what == 'child') {
            if (link_relation == 'link_is_mother') {
                node_new.parents.mother = link_id;
            } else if (link_relation == 'link_is_father') {
                node_new.parents.father = link_id;
            }
        } else if (what == 'brosis') {
            node_new.parents = { ...node.parents };
        }
        node_new.complete = true;
        node_new.is_my = true;
        node_new.collapsed = true;
        node_new.first_name_orig = node_new.first_name;
        if (what == 'parent' || what == 'child') {
            node_new.up = node.up && what == 'parent';
            node_new.down = node.down && what == 'child';
            let link_new = {
                t_source: node.id,
                t_target: node_new.id,
                source: (what == 'parent' ? node_new.id : node.id),
                target: (what == 'parent' ? node.id : node_new.id),
                is_child : true,
            };
            if (root_node.id != node.id && 'lateral_links' in node) {
                node.lateral_links.push(link_new);
                if (!node.collapsed) {
                    node.tree_links = node.lateral_links.concat(node.tree_links);
                }
            } else {
                node.tree_links.push(link_new);
            }
            nodes_by_id[node_new.id] = node_new;
            if (node.collapsed) {
                await collapse_expand(node);
            } else {
                show_node_detail(node, node === node_current || node === hovered_node);
                set_graph_data(get_pruned_tree());
            }
        }

        else if (what == 'brosis') {
            if (d_visible_nodes[link_id]) {
                let node_link = nodes_by_id[link_id]
                node_new.down = node_link.down;
                let link_new = {
                    t_source: link_id,
                    t_target: node_new.id,
                    source: link_id,
                    target: node_new.id,
                    is_child : true,
                };
                if (root_node.id != link_id && 'lateral_links' in node_link) {
                    node_link.lateral_links.push(link_new);
                    if (!node_link.collapsed) {
                        node_link.tree_links = node_link.lateral_links.concat(node_link.tree_links);
                    }
                } else {
                    node_link.tree_links.push(link_new);
                }
                nodes_by_id[node_new.id] = node_new;
                if (node_link.collapsed) {
                    await collapse_expand(node_link, false);
                } else {
                    show_node_detail(node_link, node_link === node_current || node_link === hovered_node);
                }
            }

            if (node.parents.father && node.parents.mother) {
                // Если заданы и папа, и мама, то первым уже разобрались с папой.
                // Так что сейчас связываем маму
                api_response = await api_request(api_url + '/api/addoperation/', {
                    method: 'POST',
                    auth_token: auth_data.auth_token,
                    json: {
                        operation_type_id: genesis_operations.set_mother.op,
                        user_id_from: node_new.uuid,
                        user_id_to: node.parents.mother,
                        fmt: '3d-force-graph',
                }});
                if (api_alert(api_response, 'Ошибка. Профиль создан, задан его папа, а с мамой возникла проблема')) {
                    graph_container.style.cursor = null;
                    return;
                }
                if (d_visible_nodes[node.parents.mother]) {
                    let node_link = nodes_by_id[node.parents.mother];
                    if (!node_new.down) node_new.down = node_link.down;
                    let link_new = {
                        t_source: node.parents.mother,
                        t_target: node_new.id,
                        source: node.parents.mother,
                        target: node_new.id,
                        is_child : true,
                    };
                    if (root_node.id != node.parents.mother && 'lateral_links' in node_link) {
                        node_link.lateral_links.push(link_new);
                        if (!node_link.collapsed) {
                            node_link.tree_links = node_link.lateral_links.concat(node_link.tree_links);
                        }
                    } else {
                        node_link.tree_links.push(link_new);
                    }
                    if (!nodes_by_id[node_new.id]) nodes_by_id[node_new.id] = node_new;
                    if (node_link.collapsed) {
                        await collapse_expand(node_link, false);
                    } else {
                        show_node_detail(node_link, node_link === node_current || node_link === hovered_node);
                    }
                }
            }
            set_graph_data(get_pruned_tree());
        }
        graph_container.style.cursor = null;
        $('#id_form_parent_wrap').css("display", "none");
    });

    $('#id_parent_name').on('input', function() {
        $("#id_form_parent_btn_ok").attr('disabled', $(this).val().trim().length < 5)
    });

    function mount_graph() {
        Graph = Graph(graph_container);
        if (mobile_trust_graph) {
            capGraphFrameRate(Graph.postProcessingComposer());
            Graph.d3AlphaMin(0.01);
        }
        Graph.cameraPosition({ x: 900, y: 650, z: 1100 }, { x: 0, y: 0, z: 0 }, 0);
        Graph.d3AlphaDecay(0.08);
        Graph.cooldownTicks(0);
        const controls = Graph.controls();
        if (trackball_controls) controls.staticMoving = true;
        else controls.touches.TWO = THREE.TOUCH.DOLLY_ROTATE;
        const rotateKey = trackball_controls ? 'noRotate' : 'enableRotate';
        const panKey = trackball_controls ? 'noPan' : 'enablePan';
        drag_controls = new DragControls([], Graph.camera(), Graph.renderer().domElement);
        drag_controls.addEventListener('dragstart', event => {
            const obj = event.object;
            let graph_obj = obj;
            while (graph_obj && !graph_obj.__data) graph_obj = graph_obj.parent;
            const node = graph_obj?.__data;
            if (!node) return;
            if (node === viewer_node) release_viewer_anchor();
            active_node_drag = { obj, graph_obj, node, fx: node.fx, fy: node.fy, fz: node.fz,
                rotate: controls[rotateKey], pan: controls[panKey] };
            controls[rotateKey] = controls[panKey] = trackball_controls;
            node.fx = node.x; node.fy = node.y; node.fz = node.z;
            obj.__dragStart = obj.position.clone();
            obj.__dragPrevious = obj.position.clone();
            render_lifecycle.resume();
            Graph.d3ReheatSimulation();
        });
        drag_controls.addEventListener('drag', event => {
            const state = active_node_drag;
            if (!state || state.obj !== event.object) return;
            const obj = event.object;
            if (obj !== state.graph_obj) {
                state.graph_obj.position.add(obj.position.clone().sub(obj.__dragPrevious));
                obj.__dragPrevious.copy(obj.position);
                obj.position.copy(obj.__dragStart);
            }
            const position = state.graph_obj.position;
            state.node.x = state.node.fx = position.x;
            state.node.y = state.node.fy = position.y;
            state.node.z = state.node.fz = position.z;
            Graph.d3ReheatSimulation();
        });
        const finish_node_drag = () => {
            const state = active_node_drag;
            if (!state) return;
            const node = state.node;
            for (const axis of ['x','y','z']) {
                const key = `f${axis}`;
                if (state[key] === undefined) delete node[key]; else node[key] = state[key];
            }
            delete state.obj.__dragStart; delete state.obj.__dragPrevious;
            controls[rotateKey] = state.rotate; controls[panKey] = state.pan;
            active_node_drag = null;
            Graph.d3ReheatSimulation();
        };
        drag_controls.addEventListener('dragend', finish_node_drag);
        pointer_gate = bindGraphPointerGate(Graph.renderer().domElement, controls, drag_controls, finish_node_drag);
        drag_objects_dirty = true;
        graph_mounted = true;
        render_lifecycle = bindRenderLifecycle(Graph, document);
        fit_graph_viewport();
        if (mobile_trust_graph) controls.addEventListener('change', () => {
            refresh_mobile_labels();
            render_lifecycle.idle();
        });
        refresh_viewer_anchor = () => {
            if (!viewer_anchor_active) return;
            if (viewer_anchor_refresh_frame !== null) return;
            viewer_anchor_refresh_frame = requestAnimationFrame(() => {
                viewer_anchor_refresh_frame = null;
                if (!viewer_anchor_active) return;
                if (viewer_node && viewer_node.__threeObj) {
                    anchor_viewer_node(viewer_node.__threeObj, viewer_node);
                }
                refresh_viewer_links();
                render_lifecycle.resume();
            });
        };
        Graph.controls().addEventListener('change', refresh_viewer_anchor);
        window.addEventListener('resize', () => {
            fit_graph_viewport();
            refresh_viewer_anchor();
        }, {passive: true});
        window.addEventListener('orientationchange', fit_graph_viewport, {passive: true});
        if (window.visualViewport) {
            window.visualViewport.addEventListener('resize', () => {
                fit_graph_viewport();
                refresh_viewer_anchor();
            }, {passive: true});
        }
        const sync_drag_objects = () => {
            if (drag_objects_dirty) {
                syncGraphDragObjects(drag_controls, network_layout === 'sphere' ? [] : Graph.graphData().nodes);
                drag_objects_dirty = false;
            }
        };
        Graph.onEngineTick(() => {
            sync_drag_objects();
            render_lifecycle.keepAlive();
        }).onEngineStop(() => {
            if (network_view) sync_drag_objects();
            render_lifecycle.idle();
        });
        document.querySelector('#reset-view-button').addEventListener('click', () => {
            reset_graph_view();
        });
        graph_search_input.addEventListener('input', render_graph_search_results);
        graph_search_clear.addEventListener('click', clear_graph_search);
        graph_search_toggle.addEventListener('click', () => set_graph_search_open(graph_search_body.hidden));
        graph_search_body.addEventListener('keydown', event => {
            if (event.key === 'Escape') set_graph_search_open(false);
        });
        trust_path_button.addEventListener('click', toggle_trust_path);
        graph_loading_retry.addEventListener('click', () => window.location.reload());
        if (service_mode) {
            const refresh_service_graph = () => {
                service_reader.refresh().catch(() => set_graph_loading('Не удалось обновить участников офера.'));
            };
            window.addEventListener('focus', refresh_service_graph);
            document.addEventListener('visibilitychange', () => {
                if (document.visibilityState === 'visible') refresh_service_graph();
            });
        }
    }

    if (service_mode) {
        service_reader = createServiceParticipantsReader({
            request: api_request, apiUrl: api_url, offerSid: service_offer_sid,
            getAuth: () => check_auth(false), onData: apply_service_graph, onDenied: clear_service_graph,
        });
    }
    if (!network_view) {
        mount_graph();
        set_graph_data(data);
    }

    function wait_graph_frame() {
        if (graph_load_controller.signal.aborted) return Promise.reject(new Error('Graph load aborted'));
        return new Promise((resolve, reject) => {
            const cleanup = () => {
                document.removeEventListener('visibilitychange', visible);
                graph_load_controller.signal.removeEventListener('abort', abort);
                if (frame !== null) cancelAnimationFrame(frame);
            };
            let frame = null;
            const abort = () => { cleanup(); reject(new Error('Graph load aborted')); };
            const visible = () => {
                if (document.visibilityState !== 'visible') return;
                document.removeEventListener('visibilitychange', visible);
                frame = requestAnimationFrame(() => { cleanup(); resolve(); });
            };
            graph_load_controller.signal.addEventListener('abort', abort, { once: true });
            if (document.visibilityState === 'visible') visible();
            else document.addEventListener('visibilitychange', visible);
        });
    }

    let node_batch_size = 32;
    async function append_graph_nodes(batch) {
        if (network_view) {
            data.nodes = mergeGraphNodes(data.nodes, batch, presentation_viewer);
            graph_node_count = data.nodes.filter(node => !node.presentationOnly).length;
            set_graph_loading(`Загружаем людей… ${graph_node_count}`);
            return;
        }
        for (let offset = 0; offset < batch.length;) {
            await wait_graph_frame();
            const started = performance.now();
            const consumed = Math.min(node_batch_size, batch.length - offset);
            data.nodes = mergeGraphNodes(data.nodes, batch.slice(offset, offset + consumed), presentation_viewer);
            offset += consumed;
            graph_node_count = data.nodes.filter(node => !node.presentationOnly).length;
            set_graph_data(data, true);
            set_graph_loading(`Загружаем людей… ${graph_node_count}`);
            const elapsed = performance.now() - started;
            node_batch_size = elapsed > 18 ? Math.max(32, Math.floor(node_batch_size / 2)) : Math.min(256, node_batch_size + 32);
        }
    }

    async function append_graph_links(batch) {
        const reduced_motion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
        const size = reduced_motion ? batch.length : 256;
        for (let offset = 0; offset < batch.length;) {
            if (offset && !reduced_motion) await wait_graph_frame();
            const consumed = Math.min(size, batch.length - offset);
            data.links = mergeGraphLinks(data.links, batch.slice(offset, offset + consumed), data.nodes);
            offset += consumed;
            set_graph_data(data, true);
            set_graph_loading(`Добавляем связи… ${data.links.length}`);
        }
    }

    let api_response;
    if (embedded_group) {
        api_response = await new Promise(resolve => {
            let first = true;
            window.addEventListener('message', event => {
                if (!isGroupGraphMessage(event, window.parent, window.location.origin)) return;
                if (first) {
                    first = false;
                    resolve({ ok: true, data: event.data.data });
                } else {
                    data = event.data.data;
                    set_graph_data(data);
                }
            });
            window.parent.postMessage({ type: 'group-graph-ready' }, window.location.origin);
        });
    } else if (service_mode) {
        try {
            const scoped = await service_reader.refresh();
            api_response = { ok: true, data: scoped ? { nodes: scoped.nodes, links: scoped.links } : data };
        } catch (error) {
            clear_service_graph();
            set_graph_loading(error.message || 'Не удалось загрузить участников офера.', true);
            api_response = { ok: true, data };
        }
    } else {
        try { api_response = await api_request(
            api_url + api_get_parms,
            {
                auth_token: auth_data ? auth_data.auth_token : null,
                onProgress: update_graph_loading,
                signal: graph_load_controller.signal,
                ...(service_mode || parm_user_genesis_tree ? {} : {
                    onGraphNodes: append_graph_nodes,
                    onGraphNodesComplete: async () => set_graph_loading(`Добавляем связи… ${graph_node_count} людей загружено`),
                }),
            }
        ); } catch (error) {
            if (graph_load_controller.signal.aborted) return;
            set_graph_loading(error.message || 'Не удалось загрузить граф.', true);
            return;
        }
    }
    if (api_response.ok) {
        set_graph_loading(service_mode && service_denied ? 'Нет доступа к участникам этого офера.' : 'Подготовка графа…');
        const progressive_nodes = data.nodes;
        data = api_response.data;
        if (!embedded_group && !service_mode && !parm_user_genesis_tree) data.nodes = mergeGraphNodes(progressive_nodes, data.nodes || [], presentation_viewer);
        const snapshot_links = data.links || [];
        if (!embedded_group && !service_mode && !parm_user_genesis_tree) data.links = confirmed_links.slice();
        if (parm_user_genesis_tree) {
            root_node = data.root_node;
            nodes_by_id = data.nodes_by_id;
        }
        if (service_mode) {
            document.querySelector('.menu__btns').classList.add('display--none');
            trust_path_button.hidden = true;
        } else if (parm_tg_group_chat_id && data.tg_group) {
            document.title =
                data.tg_group.title +
                ': доверия в ' + (data.tg_group == 'channel' ? 'канале' : 'группе') +
                ', благо Рода';
        } else if (parm_user_genesis_tree && data.root_node) {
            document.title = `${data.root_node.first_name}, родство, благо Рода`;
        } else if (parm_user_trusts && data.root_node) {
            document.title = `${data.root_node.first_name}, доверия и знакомства, благо Рода`;
        } else if ((parm_tg_poll_id || parm_offer_uuid) && data.question) {
            document.title = 'Опрос: ' + data.question + ', благо Рода';
        } else if (parm_videoid && data.title) {
            document.title = 'Голоса по видео: ' + data.title + ', благо Рода';
        }

        if (network_view) {
            data.links = mergeGraphLinks(data.links, snapshot_links, data.nodes);
            const progress = document.querySelector('#graph-layout-progress');
            set_graph_loading('Рассчитываем расположение…');
            progress.hidden = false;
            try {
                apply_network_layout = await calculateNetworkLayout(data, wait_graph_frame, (value, max) => {
                    progress.max = max;
                    progress.value = value;
                });
                const layout_select = document.querySelector('#graph-layout-select');
                const theme_select = document.querySelector('#graph-theme-select');
                layout_select.value = ['space', 'sphere'].includes(get_parm('layout')) ? get_parm('layout') : 'free';
                network_layout = layout_select.value;
                const sphere_radius = apply_network_layout(network_layout, data.links);
                mount_graph();
                set_graph_data(data, true);
                fit_network_sphere(sphere_radius);
                layout_select.addEventListener('change', () => {
                    if (active_node_drag) drag_controls.domElement.dispatchEvent(new PointerEvent('pointerleave'));
                    network_layout = layout_select.value;
                    fit_network_sphere(apply_network_layout(network_layout, data.links));
                    drag_objects_dirty = true;
                    render_lifecycle.resume();
                    Graph.d3ReheatSimulation();
                });
                theme_select.addEventListener('change', () => {
                    const dark = theme_select.value === 'dark';
                    document.body.classList.toggle('graph-dark', dark);
                    network_nodes.setDark(dark);
                    const link_color = link => networkLinkColor(link, dark);
                    Graph.backgroundColor(dark ? '#101826' : '#FFFFFF')
                        .linkColor(link_color).linkDirectionalArrowColor(link_color);
                    render_lifecycle.resume();
                });
                theme_select.value = 'light';
                document.querySelector('#graph-display-options').hidden = false;
            } catch (error) {
                if (!graph_load_controller.signal.aborted) set_graph_loading(error.message || 'Не удалось рассчитать граф.', true);
                return;
            } finally {
                progress.hidden = true;
            }
        } else if (parm_user_genesis_tree) {
            // if (!parm_up && !parm_down) {
                // nodes_by_id[root_node.id].collapsed = true;
                //  {
                //     node.collapsed = node.id != root_node.id;
                // }
            // }
            for (const [id, node] of Object.entries(nodes_by_id)) {
                node.first_name_orig = node.first_name;
            }
            set_graph_data(get_pruned_tree());
        } else if (embedded_group || service_mode) {
            set_graph_data(data, true);
        } else {
            set_graph_data(data, true);
            try { await append_graph_links(snapshot_links); }
            catch (error) {
                if (!graph_load_controller.signal.aborted) set_graph_loading(error.message || 'Не удалось загрузить связи.', true);
                return;
            }
        }
        update_trust_path_visibility();
        graph_loading_active = false;
        const reduced_motion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
        Graph.cooldownTicks(network_view || reduced_motion ? 0 : 60);
        if (!network_view && !reduced_motion) Graph.d3ReheatSimulation();
        if (!(service_mode && service_denied)) hide_graph_loading();
    } else {
        set_graph_loading('Не удалось загрузить граф.', true);
    }
// ----------
})();
