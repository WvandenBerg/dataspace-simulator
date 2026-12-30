// The timeline bar of an STH replay (sth-replay/server.py adds it to the frontend). Shows the
// milestones of the run; choosing one stores it in a cookie, which the server reads to answer
// the frontend's API requests, and opens the milestone's page, or reloads the current one.
(() => {
    const COOKIE = 'sth-replay-state';

    const cookieState = () =>
        document.cookie
            .split('; ')
            .find((c) => c.startsWith(COOKIE + '='))
            ?.split('=')[1];

    const choose = (milestone) => {
        document.cookie = `${COOKIE}=${milestone.id}; Path=/; SameSite=Lax; Max-Age=31536000`;
        if (milestone.page) location.assign(milestone.page);
        else location.reload();
    };

    const el = (tag, attrs = {}, ...children) => {
        const node = document.createElement(tag);
        Object.entries(attrs).forEach(([k, v]) =>
            k.startsWith('on') ? node.addEventListener(k.slice(2), v) : node.setAttribute(k, v),
        );
        children.forEach((c) => node.append(c));
        return node;
    };

    const style = `
        #sth-replay { position: fixed; left: 0; right: 0; bottom: 0; z-index: 100000;
            background: #1f2d27; color: #f3f6f4; font: 14px/1.4 system-ui, sans-serif;
            box-shadow: 0 -2px 8px rgba(0,0,0,.25); padding: 8px 16px; display: flex;
            flex-direction: column; gap: 6px; }
        #sth-replay .row { display: flex; align-items: center; gap: 12px; }
        #sth-replay .label { font-weight: 600; white-space: nowrap; }
        #sth-replay .label small { font-weight: 400; opacity: .7; margin-left: 6px; }
        #sth-replay .track { display: flex; flex: 1; gap: 4px; overflow-x: auto; }
        #sth-replay button { font: inherit; color: inherit; background: transparent; cursor: pointer;
            border: 1px solid rgba(255,255,255,.25); border-radius: 4px; padding: 3px 8px; white-space: nowrap; }
        #sth-replay button:hover:not(:disabled) { background: rgba(255,255,255,.12); }
        #sth-replay button:disabled { opacity: .35; cursor: default; }
        #sth-replay .milestone { flex: 1; min-width: 56px; text-align: center; }
        #sth-replay .milestone.current { background: #8fc49c; color: #10201a; border-color: #8fc49c; font-weight: 600; }
        #sth-replay .milestone.past { border-color: #8fc49c; }
        #sth-replay .about { opacity: .9; }
        #sth-replay .about strong { margin-right: 6px; }
        body { padding-bottom: 96px !important; }
    `;

    const render = (data) => {
        const list = data.milestones;
        const ids = list.map((m) => m.id);
        const currentId = ids.includes(cookieState()) ? cookieState() : ids[ids.length - 1];
        const current = ids.indexOf(currentId);
        const time = new Intl.DateTimeFormat('en-GB', {
            timeZone: data.timezone || 'UTC',
            hour: '2-digit',
            minute: '2-digit',
        });
        const at = (m) => time.format(new Date(m.at));

        const track = el('div', { class: 'track', role: 'group', 'aria-label': 'Milestones' });
        list.forEach((m, i) => {
            const cls = 'milestone' + (i === current ? ' current' : i < current ? ' past' : '');
            const button = el('button', { class: cls, title: m.title, onclick: () => choose(m) }, at(m));
            if (i === current) button.setAttribute('aria-current', 'step');
            track.append(button);
        });
        const step = (d) => el('button', {
            'aria-label': d < 0 ? 'Previous milestone' : 'Next milestone',
            onclick: () => choose(list[current + d]),
        }, d < 0 ? '◀' : '▶');
        const prev = step(-1);
        const next = step(1);
        prev.disabled = current === 0;
        next.disabled = current === ids.length - 1;

        const m = list[current];
        const bar = el(
            'div',
            { id: 'sth-replay', role: 'region', 'aria-label': 'Replay timeline' },
            el('div', { class: 'row' },
                el('span', { class: 'label' }, 'Replay', el('small', {}, `${data.run} · read-only`)),
                prev, track, next),
            el('div', { class: 'about' }, el('strong', {}, `${at(m)} ${m.title}.`), m.description),
        );
        document.head.append(el('style', {}, style));
        document.body.append(bar);
    };

    fetch('/_replay/milestones.json')
        .then((r) => r.json())
        .then(render);
})();
