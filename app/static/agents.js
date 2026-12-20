(() => {
    const el = id => document.getElementById('agent-' + id);
    const form = el('form'), current = el('current'), base = el('base');
    const note = el('note'), result = el('result'), more = el('more');
    let reports = [], version = 0;

    async function request(path, options) {
        const response = await fetch('/api/trajectory/history' + path, options);
        const data = await response.json();
        if (!response.ok) {
            const detail = data.detail;
            throw Error(Array.isArray(detail) ? detail.map(e => e.loc.join('.') + ' ' + e.msg).join(', ') : detail);
        }
        return data;
    }

    function add(parent, tag, text, style = '') {
        const node = document.createElement(tag);
        node.className = style;
        node.textContent = text;
        parent.append(node);
        return node;
    }

    function render(report) {
        const comparison = report.comparison;
        const title = report.passed + '/' + report.runs.length + ' passed · Policy ' + report.status;
        add(result, 'h3', title, report.status === 'passed' ? 'good' : 'bad');
        const cards = add(result, 'div', '', 'agent-metrics');
        for (const [key, label, unit, factor] of [
            ['pass_rate', 'Pass rate', '%', 100],
            ['mean_cost_microusd', 'Mean cost', ' µUSD', 1],
            ['p95_latency_ms', 'P95 latency', ' ms', 1]
        ]) {
            const card = add(cards, 'article', '');
            add(card, 'small', label);
            const fmt = n => (n * factor).toLocaleString(undefined, {maximumFractionDigits: 5});
            add(card, 'strong', fmt(report[key]) + unit);
            if (comparison) {
                const {baseline, delta} = comparison.changes[key];
                const worse = comparison.regressions.includes(key);
                add(card, 'small', (worse ? 'Regression · ' : '') + (delta > 0 ? '+' : '') +
                    fmt(delta) + (factor === 100 ? ' pp' : unit) + ' vs ' + fmt(baseline) + unit,
                    worse ? 'bad' : 'good');
            }
        }
        if (report.reliability) {
            const {k, pass_at_k, pass_all_k, modal_trace_fraction, wilson_95} = report.reliability;
            const percent = n => (100 * n).toFixed(1) + '%';
            const stats = add(result, 'article', '');
            add(stats, 'h4', 'Reliability across ' + report.runs.length + ' recordings');
            add(stats, 'p', [
                'At least one pass in ' + k + ' · ' + percent(pass_at_k),
                'All ' + k + ' pass · ' + percent(pass_all_k),
                'Most common trace · ' + percent(modal_trace_fraction)
            ].join('  /  '));
            add(stats, 'small', '95% Wilson interval for pass rate · ' + wilson_95.map(percent).join(' – '));
        }
        const download = add(result, 'button', 'Download baseline JSON');
        download.onclick = () => {
            const {policy_id, pass_rate, mean_cost_microusd, p95_latency_ms} = report;
            const data = {policy_id, pass_rate, mean_cost_microusd, p95_latency_ms};
            const link = document.createElement('a');
            link.download = 'baseline-' + report.id + '.json';
            link.href = 'data:application/json;charset=utf-8,' + encodeURIComponent(JSON.stringify(data, null, 2));
            link.click();
        };
        for (const run of report.runs) {
            const row = add(result, 'details', '');
            row.open = run.status === 'failed';
            add(row, 'summary', [run.id, run.status, run.calls + ' calls', run.latency_ms + ' ms',
                run.cost_microusd + ' µUSD'].join(' · '), row.open ? 'bad' : '');
            const steps = add(row, 'div', '', 'steps');
            run.trace.forEach((step, i) => add(steps, 'span',
                '#' + i + ' ' + (step.agent || 'Agent') + ' → ' + step.tool + ' · ' + step.status,
                step.status === 'error' ? 'bad' : ''));
            for (const {codes, index, access, field, stage} of run.violations) {
                const location = index != null ? 'Call #' + index : access != null ? 'Access #' + access :
                    [field, stage].filter(Boolean).join(' ');
                add(row, 'p', [location, codes.join(', ')].filter(Boolean).join(' · '), 'bad');
            }
            if (run.remaining_sequence.length)
                add(row, 'p', 'Unmatched steps · ' + run.remaining_sequence.join(' → '), 'bad');
        }
    }

    const option = r => new Option([r.suite, new Date(r.created).toLocaleString(),
        r.status, r.id.slice(0, 6)].join(' · '), r.id);

    async function show(reset) {
        const ticket = ++version;
        const selected = reports.find(r => r.id === current.value);
        result.replaceChildren();
        if (reset) {
            const matches = reports.filter(r => r.id !== selected?.id && r.suite === selected?.suite &&
                r.policy_id === selected.policy_id);
            base.replaceChildren(new Option('No comparison', ''), ...matches.map(option));
            base.disabled = !matches.length;
        }
        if (!selected) {
            note.textContent = 'Start with examples/benchmark-policy.json and examples/runs.json.';
            return;
        }
        note.textContent = 'Loading report…';
        try {
            const data = await request('/' + selected.id + (base.value ? '?baseline=' + base.value : ''));
            if (ticket !== version) return;
            note.textContent = 'Only reports with the same suite and policy can be compared.';
            render(data);
        } catch (e) { if (ticket === version) note.textContent = e.message; }
    }

    async function load(append = false, target = '') {
        const ticket = ++version;
        const previous = append ? current.value : target;
        try {
            const page = await request('?offset=' + (append ? reports.length : 0));
            if (ticket !== version) return;
            reports = append ? reports.concat(page) : page;
            more.hidden = page.length < 50;
            current.replaceChildren(...reports.map(option));
            if (previous && reports.some(r => r.id === previous)) current.value = previous;
            await show(true);
        } catch (e) { if (ticket === version) note.textContent = e.message; }
    }

    window.loadAgentHistory = () => load();
    more.onclick = () => load(true);
    current.onchange = () => show(true);
    base.onchange = () => show(false);
    form.onsubmit = async event => {
        event.preventDefault();
        const input = new FormData(form);
        const button = form.querySelector('button');
        button.disabled = true;
        note.textContent = 'Evaluating…';
        try {
            const policy = JSON.parse(await input.get('policy').text());
            const runs = JSON.parse(await input.get('runs').text());
            const saved = await request('?suite=' + encodeURIComponent(input.get('suite')), {
                method: 'POST', headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({policy, runs, k: Number(input.get("k"))})
            });
            await load(false, saved.id);
        } catch (e) { note.textContent = e.message; }
        finally { button.disabled = false; }
    };
})();
