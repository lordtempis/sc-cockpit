/* Personal collections use only the host listener and never enter replay frames. */
(() => {
  if (document.documentElement.hasAttribute('data-tablet')) return;
  const byId = id => document.getElementById(id);
  const body = byId('craft-body'),
    feedback = byId('craft-feedback');
  const stateNames = {
    owned: 'Manually owned',
    unowned: 'Manually unowned',
    historical: 'Historically acquired',
    uncertain: 'Ownership uncertain',
    unrecorded: 'No ownership recorded'
  };
  const labels = {
    id: 'Blueprint ID',
    name: 'Name',
    item: 'Output item ID',
    item_class: 'Output item class',
    size: 'Equipment size',
    obtainability: 'Obtainability',
    latest: 'Acquired',
    state: 'Ownership',
    sources: 'Acquisition source'
  };
  const fields = ['state', 'category', 'subcategory', 'manufacturer', 'size', 'contractor', 'faction',
    'sources', 'obtainability'
  ];
  let pinnedEnv = '',
    pinnedPlayer = '',
    activePlayer;
  let scope = {},
    view = 'list',
    ident = '',
    page = 0,
    offset = 0,
    data, generation = 0;
  let search = '',
    filters = {},
    sort = 'name',
    revision, polling = false,
    toastTimer;
  const title = s => labels[s] || s.replace(/_/g, ' ').replace(/^./, c => c.toUpperCase());
  const value = v => v === undefined || v === null ? 'Unknown' : typeof v === 'object' ? JSON.stringify(v,
    null, 2) : String(v);
  const pretty = v => stateNames[v] || value(v);
  const when = s => new Date(s).toLocaleString();

  function el(tag, text, cls) {
    const n = document.createElement(tag);
    if (text !== undefined) n.textContent = text;
    if (cls) n.className = cls;
    return n;
  }

  function group(...items) {
    const node = el('div', undefined, 'craft-actions');
    node.append(...items);
    return node;
  }

  function panel(name, parent = body) {
    const node = el('section', undefined, 'panel');
    node.append(el('h2', name));
    parent.append(node);
    return node;
  }

  function label(name, control) {
    const n = el('label', name + ' ');
    n.append(control);
    return n;
  }

  function button(name, fn) {
    const b = el('button', name);
    b.type = 'button';
    b.onclick = async () => {
      b.disabled = true;
      try {
        await fn();
      } catch (e) {
        feedback.textContent = e.message;
      } finally {
        b.disabled = false;
      }
    };
    return b;
  }

  function options(select, items, current) {
    select.replaceChildren(...items.map(([k, name]) => new Option(name, k)));
    if (current !== undefined) select.value = current;
  }

  function select(items, current, onchange) {
    const n = el('select');
    options(n, items, current);
    if (onchange) n.onchange = () => onchange(n.value);
    return n;
  }

  function input(type, v = '') {
    const n = el('input');
    n.type = type;
    n.value = v;
    return n;
  }

  function facts(parent, items) {
    const dl = el('dl', undefined, 'craft-facts');
    for (const [name, v] of items) dl.append(el('dt', name), el('dd', v));
    parent.append(dl);
  }
  async function api(q, post = false, base = scope) {
    const args = {
      ...base,
      ...q
    };
    const url = '/api/crafting' + (post ? '' : '?' + new URLSearchParams(args));
    const res = await fetch(url, post ? {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json'
      },
      body: JSON.stringify(args)
    } : {});
    const result = await res.json();
    if (!res.ok || (result.error && !result.recovery)) throw Error(result.error || 'Tracker unavailable');
    return result;
  }
  async function act(action, args = {}) {
    const result = await api({
      action,
      ...args
    }, true);
    feedback.textContent = result.queued ? 'Queued. Progress appears in tracker settings.' : 'Saved.';
    return result;
  }
  async function load() {
    const ticket = ++generation;
    try {
      const base = view === 'detail' ? scope : {
        env: pinnedEnv,
        player: pinnedPlayer
      };
      const reply = await api({
        view,
        id: ident,
        offset
      }, false, base);
      if (ticket !== generation || byId('crafting').hidden) return;
      body.replaceChildren();
      if (reply.recovery) {
        const p = panel('Collection unavailable');
        p.append(el('p', reply.error), button('Preserve database and recover', async () => {
          if (!confirm(
              'Move the current database into a backup folder and start a new collection from available logs?'
              )) return;
          const r = await act('recover');
          feedback.textContent = 'Preserved database in ' + r.backup;
          await load();
        }));
        return;
      }
      data = reply;
      scope = {
        env: data.env,
        player: data.player
      };
      options(byId('craft-env'), data.channels.map(v => [v, v]), data.env);
      options(byId('craft-profile'), Object.entries(data.profiles).map(([k, v]) => [k, v + ' · ' + k
        .slice(-6)
      ]), data.player);
      if (view === 'list') collection();
      else if (view === 'detail') detail();
      else if (view === 'activity') activity();
      else settings();
    } catch (e) {
      if (ticket === generation) feedback.textContent = e.message;
    }
  }

  function navigate(next) {
    view = next;
    offset = 0;
    page = 0;
    feedback.textContent = '';
    for (const b of byId('craft-nav').children) b.setAttribute('aria-pressed', String(b.dataset.craft === (
      next === 'detail' ? 'list' : next)));
    return load();
  }

  function openDetail(id) {
    ident = id;
    return navigate('detail');
  }

  function counts(parent) {
    const c = data.counts;
    const stats = [
      ['Owned', c.owned],
      ['Historical awards', c.awards],
      ['Matched blueprints', c.historical],
      ['Unrecorded', c.unrecorded],
      ['Unresolved awards', c.unresolved],
      [c.complete ? 'Obtainable' : 'Verified obtainable in cache', c.obtainable],
      ['Completion', c.complete && c.obtainable ? Math.round(100 * c.owned_obtainable / c.obtainable) +
        '%' : 'Unknown'
      ]
    ];
    const g = el('div', undefined, 'craft-counts');
    for (const [k, v] of stats) {
      const n = el('div');
      n.append(el('strong', v), el('span', k));
      g.append(n);
    }
    parent.append(g);
  }

  function evidence(parent, event) {
    const box = el('details');
    box.append(el('summary', when(event.stamp) + ' · ' + event.name + ' · ' + (event.matched ? 'Matched' :
      'Unresolved')));
    let loaded = false;
    box.ontoggle = async () => {
      if (!box.open || loaded) return;
      try {
        const record = await api({
          view: 'evidence',
          id: event.id
        });
        loaded = true;
        facts(box, [
          ['Source files', record.files.join('\n')],
          ['Evidence', record.origin],
          ['Patch / build', (record.patch || 'Unknown') + ' / ' + (record.build || 'Unknown')],
          ['Blueprint ID supplied', record.blueprint || 'Unknown'],
          ['Item ID supplied', record.item || 'Unknown'],
          ['Mission ID supplied', record.MissionId || 'Unknown']
        ]);
        if (record.raw) box.append(el('pre', record.raw));
      } catch (e) {
        feedback.textContent = e.message;
      }
    };
    parent.append(box);
  }

  function collection() {
    const lib = panel('Blueprint collection');
    counts(lib);
    lib.append(el('p',
      'Log awards establish historical acquisition. Only manual assessments contribute to the owned count.',
      'muted'));
    if (data.env === 'LIVE' && data.edition.version?.includes('offline reference')) {
      lib.append(el('p',
          'The offline reference contains three weapons. Download the versioned Wiki catalogue to match more awards.'
          ),
        button('Download LIVE catalogue', () => act('update')));
      const progress = el('p');
      progress.id = 'craft-progress';
      lib.append(progress);
    }
    const catalogue = panel('Catalogue'),
      query = input('search', search);
    const pager = group(),
      results = el('div', undefined, 'craft-list');
    const redraw = () => {
      page = 0;
      draw();
    };
    query.oninput = () => {
      search = query.value;
      redraw();
    };
    const sortKeys = ['name', 'category', 'latest', 'state', 'manufacturer', 'size'];
    catalogue.append(group(label('Search blueprints', query), label('Sort by', select(sortKeys.map(v => [v,
      title(v)
    ]), sort, v => {
      sort = v;
      redraw();
    }))));
    const filterBox = el('details');
    filterBox.append(el('summary', 'Filters and wishlist'));
    const controls = group();
    for (const k of fields) {
      const choices = [...new Set(data.rows.flatMap(r => [].concat(r[k] ?? []).map(value)))].sort();
      controls.append(label(title(k), select([
        ['', 'All'], ...choices.map(c => [c, pretty(c)])
      ], filters[k] || '', v => {
        filters[k] = v;
        redraw();
      })));
    }
    const wish = input('checkbox');
    wish.checked = !!filters.wish;
    wish.onchange = () => {
      filters.wish = wish.checked;
      redraw();
    };
    controls.append(label('Wishlist only', wish));
    filterBox.append(controls);
    catalogue.append(filterBox, results, pager);

    function draw() {
      const rows = data.rows.filter(r => (r.name + ' ' + r.id + ' ' + (r.search || '')).toLowerCase()
        .includes(search.trim().toLowerCase()) &&
        (!filters.wish || r.wish) && fields.every(k => !filters[k] || [].concat(r[k] ?? []).map(value)
          .includes(filters[k])));
      rows.sort((a, b) => sort === 'latest' ? (b.latest || '').localeCompare(a.latest || '') : (a[sort] ==
        null) - (b[sort] == null) || String(a[sort] ?? '').localeCompare(String(b[sort] ?? ''),
        undefined, {
          numeric: true
        }) || a.name.localeCompare(b.name));
      page = Math.min(page, Math.max(0, Math.ceil(rows.length / 50) - 1));
      results.replaceChildren();
      for (const r of rows.slice(page * 50, page * 50 + 50)) {
        const b = button(r.name, () => openDetail(r.id));
        b.append(el('small', pretty(r.state) + (r.wish ? ' · Wishlist' : '')));
        results.append(b);
      }
      if (!rows.length) results.append(el('p',
        'No matching blueprints. Import a catalogue or update from the Wiki in Tracker settings.'));
      const prev = button('Previous', () => {
          page--;
          draw();
        }),
        next = button('Next', () => {
          page++;
          draw();
        });
      prev.disabled = page === 0;
      next.disabled = (page + 1) * 50 >= rows.length;
      pager.replaceChildren(prev, el('span', rows.length ? (page * 50 + 1) + '–' + Math.min(rows.length, (
        page + 1) * 50) + ' of ' + rows.length : '0 results'), next);
    }
    draw();
    const recent = panel('Recent acquisitions');
    if (!data.recent.length) recent.append(el('p', 'No acquisitions recorded for this profile.'));
    for (const e of data.recent) evidence(recent, e);
    if (data.unresolved.length) {
      const p = panel('Resolve acquisitions');
      const event = el('select'),
        findAward = input('search');
      const awardOptions = () => options(event, data.unresolved.filter(e => e.name.toLowerCase().includes(
        findAward.value.toLowerCase())).slice(0, 100).map(e => [e.id, e.name + ' · ' + when(e.stamp)]));
      awardOptions();
      const target = input('search'),
        matches = el('select');
      const update = () => options(matches, [
        ['', 'Select an identity'], ...data.rows.filter(r => (r.name + ' ' + r.id).toLowerCase()
          .includes(target.value.toLowerCase())).slice(0, 100).map(r => [r.id, r.name + ' · ' + r.id])
      ]);
      update();
      target.oninput = update;
      const original = el('div');
      const inspect = () => {
        original.replaceChildren();
        const award = data.unresolved.find(e => e.id === event.value);
        if (award) evidence(original, award);
      };
      event.onchange = inspect;
      findAward.oninput = () => {
        awardOptions();
        inspect();
      };
      inspect();
      p.append(original);
      const allBuilds = input('checkbox');
      p.append(el('p',
          'Confirm the original award against a catalogue identity. The alias applies to this profile.'),
        group(label('Find original award', findAward), label('Original award', event), label(
            'Find catalogue entry', target), label('Match', matches), label('Apply alias across builds',
            allBuilds),
          button('Confirm alias', async () => {
            if (!matches.value || !event.value) throw Error(
              'Select an acquisition and a catalogue entry.');
            await act('alias', {
              event: event.value,
              id: matches.value,
              all_builds: allBuilds.checked
            });
            await load();
          })));
    }
  }

  function recipeInformation(container, name, contents) {
    if (contents == null || (typeof contents === 'object' && !Object.keys(contents).length)) return;
    const section = panel(name, container);
    function draw(parent, obj) {
      const fields = [];
      for (const [key, item] of Object.entries(obj)) {
        if (item == null) continue;
        if (typeof item !== 'object') {
          fields.push([Array.isArray(obj) ? 'Item' : title(key), value(item)]);
          continue;
        }
        if (!Object.keys(item).length) continue;
        const box = el('details');
        const heading = item.name || item.label || item.title || (Array.isArray(obj) ? 'Entry '+(Number(key)+1) : title(key));
        box.append(el('summary', heading));
        box.ontoggle = () => {
          if (box.open && box.children.length === 1) draw(box,item);
        };
        parent.append(box);
      }
      if (fields.length) facts(parent,fields);
    }
    if (typeof contents === 'object') draw(section,contents);
    else section.append(el('p', value(contents)));
  }

  function detail() {
    const e = data.entry,
      a = data.assessment;
    body.append(button('Back to blueprints', () => navigate('list')));
    const p = panel(e.name);
    const state = select([
      ['', 'Use acquisition evidence'],
      ['owned', 'Manually owned'],
      ['unowned', 'Manually unowned']
    ], ['owned', 'unowned'].includes(a.state) ? a.state : '');
    p.append(el('p', pretty(a.state)), group(label('Ownership assessment', state), button('Save assessment',
        async () => {
          await act('ownership', {
            id: e.id,
            value: state.value || null
          });
          await load();
        }),
      button(a.wish ? 'Remove from wishlist' : 'Add to wishlist', async () => {
        await act('wish', {
          id: e.id,
          value: !a.wish
        });
        await load();
      })));
    if (data.edition.source === 'https://api.star-citizen.wiki/api/blueprints' && e.wiki_version && !e.retained) {
      p.append(button(data.detail_cached ? 'Refresh Wiki mission and recipe details' :
        'Fetch Wiki mission and recipe details', async () => {
          feedback.textContent = 'Reading the versioned Wiki entry…';
          await act('wiki_detail', {
            id: e.id
          });
          await load();
        }));
    }
    if (Array.isArray(e.missions) && e.missions.length) {
      const missions = panel('Mission rewards');
      for (const mission of e.missions) {
        if (typeof mission === 'object' && mission !== null && mission.title) {
          const chance = typeof mission.chance === 'number' && mission.chance >= 0 && mission.chance <= 1 ?
            ' · ' + (100 * mission.chance).toLocaleString() + '%' : '';
          missions.append(el('p', mission.title + chance + (mission.reward_scope ? ' · ' + mission
            .reward_scope : '')));
        } else missions.append(el('p', value(mission)));
      }
    }
    const recipeFields = ['materials','recipe','quality'];
    for (const key of recipeFields) recipeInformation(body,title(key),e[key]);
    facts(p, Object.entries(e).filter(([k, v]) => !['name','catalogue_version',...recipeFields].includes(k) && !(k === 'missions' && Array.isArray(v)) &&
      v != null && v !== '' && (!Array.isArray(v) || v.length)).map(([k, v]) => [title(k), value(v)]));
    facts(p, [
      ['Catalogue version', (e.retained ? e.catalogue_version : data.edition.version) || 'Unknown']
    ]);
    if (data.history.length) {
      const h = panel('Acquisition evidence');
      for (const event of data.history) evidence(h, event);
    }
  }

  function activity() {
    const p = panel('Blueprint activity');
    for (const r of data.rows.slice(0, 50)) p.append(el('p', when(r.stamp) + ' · ' + r.kind + ' · ' + r
      .message));
    if (!data.rows.length) p.append(el('p', 'No activity recorded.'));
    const prev = button('Newer', () => {
        offset -= 50;
        return load();
      }),
      next = button('Older', () => {
        offset += 50;
        return load();
      });
    prev.disabled = !offset;
    next.disabled = data.rows.length <= 50;
    p.append(group(prev, next));
  }

  function settings() {
    const cfg = data.settings,
      h = data.health,
      d = data.diagnostics;
    const p = panel('Log tracker'),
      root = input('text', cfg.root || ''),
      env = select(data.channels.map(v => [v, v]), cfg.env || 'LIVE');
    const monitor = input('checkbox'),
      notifications = input('checkbox');
    monitor.checked = cfg.monitor !== false;
    notifications.checked = !!cfg.notifications;
    p.append(group(label('StarCitizen installation directory', root), label('Monitor environment', env),
      label('Live monitoring', monitor), label('Dashboard acquisition notifications', notifications),
      button('Save settings', async () => {
        await act('configure', {
          root: root.value,
          environment: env.value,
          monitor: monitor.checked,
          notifications: notifications.checked
        });
        await load();
      })));
    const progress = el('p');
    progress.id = 'craft-progress';
    p.append(progress);
    progress.textContent = healthText(h, data.job);
    p.append(group(button('Scan logs', () => act('scan')), button('Rebuild from logs', () => confirm(
          'Rescan all available logs? Existing acquisitions and manual corrections are preserved.') &&
        act('rebuild')),
      button('Record wipe for this profile', async () => {
        if (confirm('Mark earlier historical ownership uncertain for this profile?')) {
          await act('reset');
          await load();
        }
      })));
    const rate = (n, total) => total ? (100 * n / total).toFixed(1) + '% (' + n + '/' + total + ')' :
      'No samples';
    facts(p, [
      ['Active Game.log', h.path || 'Waiting for installation'],
      ['Last completed scan', cfg.last_scan ? when(cfg.last_scan) : 'Never'],
      ['Reader patch / exact build', (h.patch || 'Unknown') + ' / ' + (h.build || 'Unknown')],
      ['File version', h.file_version || 'Unknown'],
      ['Builds in this profile’s awards', d.builds.join(', ') || 'Unknown'],
      ['Environment parse rate', rate(d.parsed, d.parsed + d.rejected)],
      ['Duplicate occurrences', d.duplicates],
      ['File errors', h.errors],
      ['Profile acquisitions', d.events],
      ['Catalogue match rate', rate(d.matched, d.events)],
      ['Unresolved awards', d.unresolved],
      ['Unresolved names', d.unresolved_names.join(', ') || 'None']
    ]);
    const cat = panel('Catalogue updates'),
      cv = input('text'),
      file = input('file');
    file.accept = '.json';
    facts(cat, [
      ['Cached edition', data.edition.version || 'None'],
      ['Updated', data.edition.updated || 'Unknown'],
      ['Source', data.edition.source || 'Unknown'],
      ['Build compatibility', data.compatibility || 'Unknown']
    ]);
    cat.append(group(label('Wiki version code (optional for LIVE)', cv), button('Download Wiki catalogue',
    () => act('update', {
      version: cv.value
    })), label('Local catalogue JSON', file), button('Install catalogue', async () => {
      if (!file.files.length) throw Error('Select a catalogue file.');
      await act('catalogue', {
        document: JSON.parse(await file.files[0].text())
      });
      await load();
    })));
    const transfer = panel('Collection import and export'),
      subset = select(['all', 'ownership', 'events', 'unresolved', 'wishlist'].map(v => [v, title(v)])),
      encoding = select([
        ['json', 'JSON'],
        ['csv', 'CSV']
      ]);
    transfer.append(group(label('Export records', subset), label('Format', encoding), button(
      'Download export', async () => {
        const r = await api({
          view: 'export',
          subset: subset.value,
          encoding: encoding.value
        });
        const url = URL.createObjectURL(new Blob([r.content], {
            type: 'application/octet-stream'
          })),
          link = el('a');
        link.href = url;
        link.download = 'sc-cockpit-' + data.env + '-' + subset.value + '.' + encoding.value;
        link.click();
        setTimeout(() => URL.revokeObjectURL(url), 5000);
      })));
    const upload = input('file'),
      report = el('p');
    upload.accept = '.csv,.json';
    let approved = null;
    const restore = input('checkbox'),
      external = input('checkbox');
    const apply = button('Import previewed records', async () => {
      if (!approved) return;
      const r = await act('import', approved);
      scope.player = pinnedPlayer = r.profile;
      await load();
      feedback.textContent = 'Imported ' + r.added + ' records. Conflicts skipped: ' + r.conflicts;
    });
    apply.disabled = true;
    upload.onchange = restore.onchange = external.onchange = () => {
      approved = null;
      apply.disabled = true;
      report.textContent = '';
    };
    transfer.append(group(label('Collection file', upload), label(
      'Restore original profile from native backup', restore), label(
      'Assign Blueprint Finder CSV to selected profile and environment', external), button(
      'Preview import', async () => {
        if (!upload.files.length) throw Error('Select a collection file.');
        const args = {
            content: await upload.files[0].text(),
            restore: restore.checked,
            external: external.checked
          },
          r = await api({
            action: 'preview',
            ...args
          }, true);
        approved = args;
        apply.disabled = !r.added;
        report.textContent = 'Destination ' + scope.env + ' / ' + r.profile + ' · ' + r.added +
          ' new · ' + r.duplicates + ' duplicates · ' + r.conflicts +
          ' conflicting records will be skipped.';
      }), apply), report);
  }

  function healthText(h, job) {
    return h.status + ' · ' + h.processed + '/' + h.total + ' log files · Catalogue update: ' + job;
  }
  byId('craft-env').onchange = e => {
    pinnedEnv = e.target.value;
    pinnedPlayer = '';
    scope = {
      env: pinnedEnv
    };
    navigate('list');
  };
  byId('craft-profile').onchange = e => {
    scope.player = pinnedPlayer = e.target.value;
    navigate('list');
  };
  for (const b of byId('craft-nav').children) b.onclick = () => navigate(b.dataset.craft);
  async function poll() {
    if (polling || document.hidden) return;
    polling = true;
    try {
      const r = await api({
        view: 'status', ...(revision === undefined ? {} : {since:revision})
      });
      if (r.recovery) return;
      if (r.awards?.length) {
        const toast = byId('craft-toast');
        toast.textContent = 'Blueprint acquired · ' + r.awards.slice(0,4).join(' · ') + (r.awards.length>4 ? ' · '+(r.awards.length-4)+' more in Activity' : '');
        toast.hidden = false;
        clearTimeout(toastTimer);
        toastTimer = setTimeout(() => toast.hidden = true, 8000);
      }
      if (!byId('crafting').hidden) {
        if (view !== 'settings' && ((revision !== undefined && revision !== r.revision) || (!
            pinnedPlayer && view === 'list' && r.health.player !== activePlayer))) await load();
        const p = byId('craft-progress');
        if (p) p.textContent = healthText(r.health, r.job);
      }
      revision = r.revision;
      activePlayer = r.health.player;
    } catch (e) {
      if (!byId('crafting').hidden) feedback.textContent = e.message;
    } finally {
      polling = false;
    }
  }
  window.openCrafting = load;
  if (!byId('crafting').hidden) load();
  poll();
  setInterval(poll, 2000);
})();
