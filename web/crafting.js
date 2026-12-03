/* Personal collections use only the host listener and never enter replay frames. */
(() => {
  if (document.documentElement.hasAttribute('data-tablet')) return;
  const byId = id => document.getElementById(id);
  const body = byId('craft-body'),
    feedback = byId('craft-feedback');
  const stateNames = {
    owned: 'Confirmed by you',
    unowned: 'Marked unowned',
    awarded: 'Award recorded',
    default: 'Default access',
    unmatched: 'Needs a catalogue match',
    uncertain: 'Before recorded wipe',
    unrecorded: 'No ownership evidence'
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
    parentView = 'list',
    offset = 0,
    data, generation = 0;
  const newBrowser = () => ({search: '', filters: {}, sort: 'category', shelf: 'current', page: 0});
  const browsers = {list: newBrowser(), catalogue: newBrowser()};
  let revision, lastJob, polling = false,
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
    body.inert = true;
    try {
      const nested = ['detail', 'award', 'confirm'].includes(view);
      const base = nested ? scope : {
        env: pinnedEnv,
        player: pinnedPlayer
      };
      const reply = await api({
        view: ['catalogue', 'confirm'].includes(view) ? 'list' : view,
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
      if (reply.env !== scope.env || reply.player !== scope.player) {
        browsers.list = newBrowser();
        browsers.catalogue = newBrowser();
      }
      data = reply;
      scope = {
        env: data.env,
        player: data.player
      };
      options(byId('craft-env'), data.channels.map(v => [v, v]), data.env);
      const profileLabels = Object.values(data.profiles);
      options(byId('craft-profile'), Object.entries(data.profiles).map(([k, v]) =>
        [k, profileLabels.indexOf(v) === profileLabels.lastIndexOf(v) ? v : v + ' · ' + k.slice(-6)]), data.player);
      if (view === 'list' || view === 'catalogue') collection();
      else if (view === 'detail') detail();
      else if (view === 'award') {
        if (data.event.matched) return openDetail(data.event.matched);
        awardDetail();
      }
      else if (view === 'confirm') confirmLibrary();
      else if (view === 'activity') activity();
      else settings();
    } catch (e) {
      if (ticket === generation && !byId('crafting').hidden) {
        body.replaceChildren();
        const retry = panel('Could not open this view');
        retry.append(button('Try again', load));
        feedback.textContent = e.message;
      }
    } finally {
      if (ticket === generation) body.inert = false;
    }
  }

  function navigate(next) {
    if (next === 'list' || next === 'catalogue') parentView = next;
    view = next;
    offset = 0;
    feedback.textContent = '';
    for (const b of byId('craft-nav').children) b.setAttribute('aria-pressed', String(b.dataset.craft === (
      ['detail', 'award', 'confirm'].includes(next) ? parentView : next)));
    return load();
  }

  function openDetail(id) {
    ident = id;
    return navigate('detail');
  }

  function counts(parent, stats) {
    const g = el('dl', undefined, 'craft-counts');
    for (const [k, v] of stats) {
      const n = el('div');
      n.append(el('dt', k), el('dd', v.toLocaleString()));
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

  function stateLabel(row) {
    if (row.state === 'awarded') return row.origin === 'import' ? 'Imported award' : 'Game log award';
    return pretty(row.state);
  }

  function backToLibrary() {
    return button(parentView === 'catalogue' ? '← Catalogue' : '← My blueprints', () => navigate(parentView));
  }

  function catalogueUpdate(parent) {
    if (data.env !== 'LIVE' || !data.edition.version?.includes('offline reference')) return;
    const notice = el('div', undefined, 'craft-notice');
    notice.append(el('span', 'The offline catalogue covers three weapons. Download the full LIVE catalogue to identify more awards.'),
      button('Download LIVE catalogue', () => act('update')));
    const progress = el('span', undefined, 'muted');
    progress.id = 'craft-progress';
    notice.append(progress);
    parent.append(notice);
  }

  function collection() {
    const mine = view === 'list', browser = browsers[view];
    const groups = data.award_groups.map(g => ({...g, award: true}));
    const current = r => ['owned', 'awarded', 'default', 'unmatched'].includes(r.state);
    const wishlist = data.rows.filter(r => r.wish);
    const uncertain = [...data.rows, ...groups].filter(r => r.state === 'uncertain');
    if (mine) {
      counts(body, [['Identified owned', data.counts.owned], ['Default access', data.counts.defaults],
        ['Unmatched award names', groups.filter(current).length]]);
    }
    const library = panel(mine ? 'Blueprint library' : 'Blueprint catalogue');
    const header = el('div', undefined, 'craft-section-head');
    header.append(library.firstElementChild);
    library.append(header);
    if (mine) {
      header.append(button('Confirm from game list', () => navigate('confirm')));
      library.append(el('p', data.wipe ? 'Ownership uses confirmed entries and awards since the wipe on ' +
        when(data.wipe) + '.' : 'Ownership uses confirmed entries and recorded awards. Record a wipe in tracker settings if your collection has reset.', 'muted'));
    }
    if (!mine || groups.length) catalogueUpdate(library);

    const shelf = el('div', undefined, 'craft-shelves');
    if (mine) {
      shelf.setAttribute('role', 'group');
      shelf.setAttribute('aria-label', 'Library views');
      for (const [key, name] of [['current', 'Current library'], ['wishlist', 'Wishlist · ' + wishlist.length],
          ['past', 'Before wipe · ' + uncertain.length]]) {
        const b = button(name, () => {
          browser.shelf = key;
          browser.page = 0;
          for (const node of shelf.children) node.setAttribute('aria-pressed', String(node === b));
          draw();
        });
        b.setAttribute('aria-pressed', String(browser.shelf === key));
        shelf.append(b);
      }
      library.append(shelf);
    }
    const query = input('search', browser.search);
    query.placeholder = 'Blueprint name or ID';
    const redraw = () => { browser.page = 0; draw(); };
    query.oninput = () => { browser.search = query.value; redraw(); };
    const sortKeys = ['category', 'name', 'latest', 'state', 'manufacturer', 'size'];
    const toolbar = group(label('Search', query), label('Sort by', select(sortKeys.map(k => [k,
      k === 'latest' ? 'Latest award' : title(k)]), browser.sort, v => {
      browser.sort = v;
      redraw();
    })));
    toolbar.classList.add('craft-search');
    library.append(toolbar);

    const all = mine ? [...data.rows, ...groups] : data.rows;
    const filterBox = el('details', undefined, 'craft-filters');
    const filterLabel = el('summary');
    const controls = group();
    const inputs = [];
    for (const k of fields) {
      const choices = [...new Set(all.flatMap(r => [].concat(r[k] ?? []).map(value)))].sort();
      if (!choices.length) continue;
      const control = select([['', 'All'], ...choices.map(c => [c, pretty(c)])], browser.filters[k] || '', v => {
        browser.filters[k] = v;
        redraw();
      });
      inputs.push(control);
      controls.append(label(title(k), control));
    }
    function clearFilters() {
      browser.filters = {};
      query.value = browser.search = '';
      for (const node of inputs) node.value = '';
      redraw();
    }
    controls.append(button('Clear filters and search', clearFilters));
    filterBox.append(filterLabel, controls);
    library.append(filterBox);

    const results = el('div', undefined, 'craft-list'), pager = group();
    library.append(results, pager);
    const category = r => r.award ? 'Unmatched awards' : r.category || 'Uncategorized';
    const compare = (a, b) => String(a ?? '').localeCompare(String(b ?? ''), undefined, {numeric: true});
    function draw() {
      const filterCount = Object.values(browser.filters).filter(Boolean).length;
      filterLabel.textContent = filterCount ? 'Filters · ' + filterCount + ' active' : 'Filters';
      const source = !mine ? all : browser.shelf === 'past' ? uncertain :
        browser.shelf === 'wishlist' ? wishlist : all.filter(current);
      const needle = browser.search.trim().toLowerCase();
      const rows = source.filter(r => [r.name, r.id, r.search, r.category, r.manufacturer].some(
        v => typeof v === 'string' && v.toLowerCase().includes(needle)) &&
        fields.every(k => !browser.filters[k] || [].concat(r[k] ?? []).map(value).includes(browser.filters[k])));
      const sort = browser.sort;
      rows.sort((a, b) => {
        let order;
        if (sort === 'category') order = Number(!!a.award) - Number(!!b.award) || compare(category(a), category(b));
        else if (sort === 'latest') order = compare(b.latest, a.latest);
        else order = (a[sort] == null) - (b[sort] == null) || compare(a[sort], b[sort]);
        return order || compare(a.name, b.name) || compare(a.id, b.id);
      });
      browser.page = Math.min(browser.page, Math.max(0, Math.ceil(rows.length / 50) - 1));
      const start = browser.page * 50;
      results.replaceChildren();
      let lastGroup;
      for (const r of rows.slice(start, start + 50)) {
        const section = category(r);
        if (sort === 'category' && lastGroup !== section) results.append(el('h3', section));
        lastGroup = section;
        const b = button('', () => {
          ident = r.id;
          return navigate(r.award ? 'award' : 'detail');
        });
        const name = el('span', undefined, 'craft-name');
        name.append(el('strong', r.name));
        const meta = [sort !== 'category' && section, r.manufacturer, r.wish && 'Wishlist',
          r.occurrences > 1 && r.occurrences + ' awards'].filter(Boolean);
        if (sort === 'latest' && r.latest) meta.push(when(r.latest));
        if (meta.length) name.append(el('small', meta.join(' · ')));
        const status = el('span', stateLabel(r), 'craft-state');
        status.dataset.state = r.state;
        const arrow = el('span', '›', 'craft-arrow');
        arrow.setAttribute('aria-hidden', 'true');
        b.append(name, status, arrow);
        results.append(b);
      }
      pager.replaceChildren();
      if (!rows.length) {
        const empty = el('div', undefined, 'craft-empty');
        if (needle || filterCount) empty.append(el('p', 'No blueprints match these filters.'), button('Clear search and filters', clearFilters));
        else if (!mine) empty.append(el('p', 'Install a catalogue for this environment to browse its blueprints.'), button('Open tracker settings', () => navigate('settings')));
        else if (browser.shelf === 'past') empty.append(el('p', 'No blueprints awaiting confirmation after a recorded wipe.'));
        else if (browser.shelf === 'wishlist') empty.append(el('p', 'Open a blueprint in the catalogue to add it to your wishlist.'), button('Browse catalogue', () => navigate('catalogue')));
        else empty.append(el('p', 'No blueprint evidence for this player yet. Check the selected installation and scan the game logs, or confirm names from your in-game library.'),
          button('Open log tracker', () => navigate('settings')), button('Browse catalogue', () => navigate('catalogue')));
        results.append(empty);
        return;
      }
      const range = el('span', (start + 1) + '–' + Math.min(start + 50, rows.length) + ' of ' + rows.length);
      if (rows.length <= 50) { pager.append(range); return; }
      const prev = button('Previous', () => { browser.page--; draw(); });
      const next = button('Next', () => { browser.page++; draw(); });
      prev.disabled = !browser.page;
      next.disabled = start + 50 >= rows.length;
      pager.append(prev, range, next);
    }
    draw();
    if (!mine && data.counts.complete && data.counts.obtainable) {
      library.append(el('p', data.counts.owned_obtainable + ' of ' + data.counts.obtainable + ' obtainable blueprints owned.', 'muted'));
    }
  }

  function awardDetail() {
    body.append(backToLibrary());
    const event = data.event;
    const p = panel(event.name);
    p.append(el('p', 'This name appeared in an award for this player. Choose a catalogue match to link its recipe and acquisition history.', 'muted'));
    const h = panel('Award history');
    for (const e of data.history) evidence(h, e);
    catalogueUpdate(p);
    if (!data.targets.length) {
      p.append(button('Open catalogue settings', () => navigate('settings')));
      return;
    }
    const find = input('search'), matches = el('select'), allBuilds = input('checkbox');
    function searchTargets() {
      const needle = find.value.trim().toLowerCase();
      options(matches, [['', 'Select a blueprint'], ...data.targets.filter(r =>
        (r.name + ' ' + r.id).toLowerCase().includes(needle)).slice(0, 100).map(r => [r.id, r.name + ' · ' + r.id])]);
    }
    searchTargets();
    find.oninput = searchTargets;
    p.append(group(label('Search catalogue', find), label('Catalogue match', matches)),
      group(label('Apply across builds', allBuilds), button('Confirm match', async () => {
        if (!matches.value) throw Error('Select a catalogue entry first.');
        await act('alias', {event: event.id, id: matches.value, all_builds: allBuilds.checked});
        await openDetail(matches.value);
      })), el('p', 'Award build · ' + (event.build || 'unknown'), 'muted'));
  }

  function confirmLibrary() {
    body.append(backToLibrary());
    const p = panel('Confirm from game list');
    p.append(el('p', 'Open your blueprint list in the in-game Fabricator. Paste the names you can access, one per line. You can also paste text copied from a screenshot.'));
    catalogueUpdate(p);
    const names = el('textarea');
    names.rows = 7;
    const result = el('div', undefined, 'craft-preview');
    const destination = {...scope};
    const ticket = generation;
    let version = 0;
    names.oninput = () => { version++; result.replaceChildren(); };
    const preview = button('Preview matches', async () => {
      const requested = ++version;
      const report = await api({action: 'match_names', content: names.value}, true, destination);
      if (requested !== version || ticket !== generation) return;
      result.replaceChildren();
      const additions = report.matches.filter(r => !r.state);
      const items = el('ul');
      for (const r of report.matches) {
        const action = r.state === 'owned' ? 'Already confirmed' : r.state === 'unowned' ? 'Skipped · marked unowned' : 'Confirm as owned';
        items.append(el('li', r.name + ' · ' + action));
      }
      for (const name of report.unmatched) items.append(el('li', name + ' · No unique catalogue match'));
      result.append(el('h3', 'Review matches for ' + data.profiles[destination.player] + ' · ' + destination.env), items);
      if (!additions.length) return;
      const content = JSON.stringify({format: 'sc-cockpit.collection/1', environment: destination.env,
        profile: destination.player, rows: additions.map(r => ({kind: 'ownership', id: r.id, state: 'owned'}))});
      result.append(button('Confirm ' + additions.length + (additions.length === 1 ? ' blueprint' : ' blueprints'), async () => {
        const saved = await api({action: 'import', content}, true, destination);
        if (ticket !== generation) return;
        browsers.list = newBrowser();
        await navigate('list');
        feedback.textContent = saved.added + ' confirmed · ' + saved.duplicates + ' already confirmed · ' + saved.conflicts + ' conflicts skipped.';
      }));
    });
    p.append(label('Blueprint names', names), group(preview), result);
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
        let heading = item.name || item.label || item.title || (Array.isArray(obj) ? 'Entry '+(Number(key)+1) : title(key));
        if (name === 'Materials') {
          if (typeof item.quantity_scu === 'number') heading += ' · ' + item.quantity_scu.toLocaleString() + ' SCU';
          else if (typeof item.quantity === 'number') heading += ' × ' + item.quantity.toLocaleString();
        }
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
    body.append(backToLibrary());
    const p = panel(e.name);
    const description = [e.category, e.subcategory, e.manufacturer, a.size != null && 'Size ' + a.size,
      e.craft_time_label && 'Craft time · ' + e.craft_time_label].filter(Boolean);
    if (description.length) p.append(el('p', description.join(' · '), 'muted'));
    if (e.description) p.append(el('p', value(e.description)));
    const status = el('span', stateLabel(a), 'craft-state');
    status.dataset.state = a.state;
    const summary = group(status);
    if (a.latest) summary.append(el('span', 'Latest award · ' + when(a.latest), 'muted'));
    if (e.retained) summary.append(el('span', 'From an earlier catalogue', 'muted'));
    p.append(summary);
    const state = select([
      ['', 'Use automatic evidence'],
      ['owned', 'Confirm owned'],
      ['unowned', 'Mark unowned']
    ], ['owned', 'unowned'].includes(a.state) ? a.state : '');
    p.append(group(label('Ownership', state), button('Save assessment',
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
    const metadata = el('details');
    metadata.append(el('summary', 'Catalogue record'));
    facts(metadata, Object.entries(e).filter(([k, v]) => !['name','description','category','subcategory','manufacturer','size','craft_time_label','catalogue_version',...recipeFields].includes(k) && !(k === 'missions' && Array.isArray(v)) &&
      v != null && v !== '' && (!Array.isArray(v) || v.length)).map(([k, v]) => [title(k), Array.isArray(v) ? v.map(value).join(', ') : value(v)]));
    facts(metadata, [
      ['Catalogue version', (e.retained ? e.catalogue_version : data.edition.version) || 'Unknown']
    ]);
    body.append(metadata);
    if (data.history.length) {
      const h = panel('Acquisition evidence');
      for (const event of data.history) evidence(h, event);
    }
  }

  function activity() {
    const p = panel('Blueprint activity');
    const journal = el('ul', undefined, 'journal craft-journal');
    for (const r of data.rows.slice(0, 50)) {
      const row = el('li');
      row.append(el('time', when(r.stamp)), el('span', title(r.kind)), el('span', r.message));
      journal.append(row);
    }
    p.append(journal);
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
    navigate('list');
  };
  byId('craft-profile').onchange = e => {
    pinnedEnv = byId('craft-env').value;
    pinnedPlayer = e.target.value;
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
        const revised = revision !== undefined && revision !== r.revision;
        if ((['list', 'catalogue', 'activity'].includes(view) && (revised || (!pinnedPlayer && r.health.player !== activePlayer))) ||
            (view === 'award' && revised && lastJob !== r.job && r.job.startsWith('Updated'))) await load();
        const p = byId('craft-progress');
        if (p) p.textContent = view === 'settings' ? healthText(r.health, r.job) : r.job === 'Idle' ? '' : r.job;
      }
      revision = r.revision;
      lastJob = r.job;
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
