const ATTITUDES = new Set(['a', 't', 'mt']);
export function hasServiceOfferParameter(search) {
  return new URLSearchParams(search).has('service_offer_sid');
}

export function adaptServiceParticipants(payload) {
  const participants = Array.isArray(payload && payload.participants) ? payload.participants : [];
  const nodes = participants.filter(node => node && (typeof node.id === 'number' || typeof node.id === 'string') && node.uuid)
    .map(node => ({
      id: node.id,
      uuid: String(node.uuid),
      first_name: typeof node.first_name === 'string' ? node.first_name : 'Участник',
      photo: typeof node.photo === 'string' ? node.photo : '',
      gender: node.gender === 'm' || node.gender === 'f' ? node.gender : '',
      is_executor: Boolean(node.is_executor),
      is_viewer: Boolean(node.is_viewer),
    }));
  const eligible = new Set(nodes.map(node => String(node.id)));
  const links = (Array.isArray(payload && payload.links) ? payload.links : [])
    .filter(link => link && ATTITUDES.has(link.attitude) &&
      eligible.has(String(link.source)) && eligible.has(String(link.target)))
    .map(link => ({ source: link.source, target: link.target, attitude: link.attitude }));
  const offer = payload && payload.offer || {};
  return {
    offer: {
      offer_sid: typeof offer.offer_sid === 'string' ? offer.offer_sid : '',
      title: typeof offer.title === 'string' ? offer.title : '',
      address: typeof offer.address === 'string' ? offer.address : '',
    },
    nodes,
    links,
  };
}

export function clearServiceSelection({ nodeCurrent, showNodeDetail, setNodeCurrent, setHoveredNode, menuWrapper, menuTitleSpan }) {
  showNodeDetail(nodeCurrent, false);
  setNodeCurrent({});
  setHoveredNode(null);
  menuWrapper.classList.remove('menu-wrapper--active');
  menuTitleSpan.textContent = '';
}

export function clearServiceGraph({ clearSelection, setServiceOfferContext, serviceContextNode, setData, graphMounted,
  setGraphData, trustPathButton, document }) {
  setServiceOfferContext(null);
  serviceContextNode.textContent = 'Нет доступа к участникам этого офера.';
  serviceContextNode.hidden = false;
  clearSelection();
  const emptyGraph = { nodes: [], links: [] };
  setData(emptyGraph);
  if (graphMounted()) setGraphData(emptyGraph);
  trustPathButton.hidden = true;
  document.title = 'Участники офера · Благо Рода';
}

export function createServiceParticipantsReader({ request, apiUrl, offerSid, getAuth, onData, onDenied }) {
  let generation = 0;
  return {
    async refresh() {
      const requestGeneration = ++generation;
      let auth;
      let response;
      try {
        auth = await getAuth();
        if (requestGeneration !== generation) return null;
        if (!auth || !auth.auth_token) {
          generation += 1;
          onDenied();
          return null;
        }
        response = await request(new URL('/api/service/participants', apiUrl).toString(), {
          params: { offer_sid: offerSid },
          auth_token: auth.auth_token,
        });
      } catch (error) {
        if (requestGeneration !== generation) return null;
        throw error;
      }
      if (requestGeneration !== generation) return null;
      if ([401, 403, 404].includes(response.status)) {
        generation += 1;
        onDenied();
        return null;
      }
      if (!response.ok) throw response;
      if (!response.data) throw Object.assign(new Error('Нет данных об участниках офера.'), { errorType: 'processing' });
      const data = adaptServiceParticipants(response.data);
      onData(data);
      return data;
    },
  };
}
