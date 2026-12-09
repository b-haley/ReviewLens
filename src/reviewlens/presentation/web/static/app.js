'use strict';
const $=id=>document.getElementById(id), base='/api/v1/analyses';
let selected=null, loaded=null, polling=false, submitting=false, markets=null, resources=null;
const previewBase='/api/v1/preview';
let preview=null, previewTimer=null, previewGeneration=0, openingPreview=Promise.resolve();
const stateKey = 'reviewlens-session';
let previewConsumed = false;
let consumedVariants = [];
let consumedProductImage = null;
const states={pending:'В очереди',running:'Анализ',cancelling:'Отмена',cancelled:'Отменено',completed:'Готово',partial:'Частичный результат',failed:'Ошибка',interrupted:'Прервано'};
const activeStates=['pending','running','cancelling'];
function el(tag,text,cls){const node=document.createElement(tag);if(text!==undefined)node.textContent=String(text);if(cls)node.className=cls;return node;}
async function api(url,body){const options=body===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json','X-ReviewLens-Client':'web'},body:JSON.stringify(body)};const r=await fetch(url,options);const data=await r.json();if(!r.ok)throw Object.assign(Error(typeof data.detail==='string'?data.detail:`Ошибка ${r.status}`),{status:r.status});return data;}
function error(e){$('error').textContent=e.message;}
function number(n){return n==null?'Нет данных':Number(n).toLocaleString('ru-RU',{maximumFractionDigits:2});}
function duration(n){return n==null?'Не измерено':number(n)+' с';}
function marketName(m){return m==='wb'?'Wildberries':String(m||'').toUpperCase();}
function tone(m){return m.tone||'neutral';}
function qualitative(m){return m.qualitative||'';}
let activeReviews = null;

function bindReviewButtons(view, cardIndex) {
    for (const metric of [...view.overview, ...view.content, ...view.groups.flatMap(group => group.metrics)]) {
        if (metric.review_scope === undefined) continue;
        metric.reviewsUrl = `${base}/${selected}/cards/${cardIndex}/metrics/${metric.review_scope}/${encodeURIComponent(metric.key)}/reviews`;
    }
}

function metricHeading(metric) {
    const header = el('div', undefined, 'metric-heading');
    header.append(el('h4', metric.title));
    if (metric.reviewsUrl) {
        const button = el('button', 'Посмотреть отзывы');
        button.type = 'button';
        button.onclick = () => openReviews(metric);
        header.append(button);
    }
    return header;
}

function reviewCard(review) {
    const card = el('article', undefined, 'review-card');
    const header = el('div', undefined, 'review-card-heading');
    const rating = review.rating ? '★'.repeat(review.rating) + '☆'.repeat(5 - review.rating) : 'Оценка неизвестна';
    const date = review.date ? review.date.split('-').reverse().join('.') : 'Дата неизвестна';
    header.append(el('strong', rating), el('span', date, 'muted'));
    card.append(header, el('p', review.text || 'Отзыв без текста', 'review-text'));
    card.append(el('p', review.has_photo === true ? 'С фото' : review.has_photo === false ? 'Без фото' : 'Фото: нет данных', 'muted'));
    return card;
}

$('review-dialog-close').onclick = () => $('review-dialog').close();
$('review-dialog').onclose = () => { activeReviews = null; };

async function openReviews(metric) {
    const request = {metric};
    activeReviews = request;
    $('review-dialog-title').textContent = metric.title;
    $('review-dialog-body').replaceChildren(el('p', 'Загрузка отзывов…', 'muted'));
    $('review-dialog').showModal();
    try {
        request.data = await api(metric.reviewsUrl);
        if (activeReviews === request) showReviewList(request);
    } catch (e) {
        if (activeReviews === request) $('review-dialog-body').replaceChildren(el('p', e.message, 'error'));
    }
}

function showReviewList(request, notice = '') {
    $('review-dialog-title').textContent = request.metric.title;
    const body = $('review-dialog-body');
    const rows = request.data.reviews;
    const summary = el('p', `Отзывов: ${rows.length} · Без текста: ${rows.filter(row => !row.text).length}`, 'muted');
    body.replaceChildren(summary);
    if (notice) {
        const message = el('p', notice);
        message.setAttribute('role', 'status');
        body.append(message);
    }
    for (const row of rows) {
        const card = reviewCard(row);
        if (row.can_correct) {
            const action = el('button', row.submitted ? 'Исправление отправлено' : 'Не соответствует разделу');
            action.type = 'button';
            action.disabled = row.submitted;
            action.onclick = () => showCorrection(request, row);
            card.querySelector('.review-card-heading').append(action);
        }
        body.append(card);
    }
}

function showCorrection(request, review) {
    $('review-dialog-title').textContent = 'Уточнить оценку отзыва';
    const form = el('form');
    const grid = el('div', undefined, 'feedback-grid');
    const choicesByHead = new Map();
    for (const section of request.data.sections) {
        const fieldset = el('fieldset');
        fieldset.append(el('legend', section.title));
        choicesByHead.set(section.key, section.choices);
        for (const [index, choice] of section.choices.entries()) {
            const label = el('label', undefined, 'feedback-choice');
            const input = el('input');
            input.type = 'radio';
            input.name = section.key;
            input.value = index;
            input.checked = choice.value === false || choice.value === 'not_mentioned';
            label.append(input, choice.label);
            fieldset.append(label);
        }
        grid.append(fieldset);
    }
    const actions = el('div', undefined, 'review-card-heading');
    const back = el('button', 'Назад к отзывам');
    back.type = 'button';
    back.onclick = () => showReviewList(request);
    const send = el('button', 'Отправить');
    send.type = 'submit';
    const message = el('p', '', 'error');
    message.setAttribute('role', 'alert');
    actions.append(back, send);
    form.append(grid, actions, message);
    $('review-dialog-body').replaceChildren(el('p', `Не соответствует разделу «${request.metric.title}»`), reviewCard(review), form);
    form.onsubmit = async event => {
        event.preventDefault();
        if (send.disabled) return;
        send.disabled = true;
        back.disabled = true;
        message.textContent = '';
        const labels = Object.fromEntries([...new FormData(form)].map(([head, value]) => [head, choicesByHead.get(head)[value].value]));
        try {
            await api(`${request.metric.reviewsUrl}/${review.id}/feedback`, {labels});
            review.submitted = true;
            if (activeReviews === request) showReviewList(request, 'Исправление отправлено.');
        } catch (e) {
            message.textContent = e.message;
            send.disabled = false;
            back.disabled = false;
        }
    };
}
function photo(url, fallback, cls) {
    const frame = el('div', undefined, cls);
    if (fallback) frame.append(el('span', fallback));
    if (url) {
        const img = el('img');
        img.alt = '';
        img.referrerPolicy = 'no-referrer';
        img.onload = () => { frame.replaceChildren(img); };
        img.src = url;
    }
    return frame;
}

function productCard(product, market, assessment) {
    const box = el('div', undefined, 'product');
    const info = el('div', undefined, 'product-info');
    const title = el('h3', product.title);
    if (product.link) {
        const link = el('a', '(ссылка)', 'product-link');
        link.href = product.link;
        link.target = '_blank';
        link.rel = 'noopener noreferrer';
        title.append(' ', link);
    }
    const metadata = el('div', undefined, 'product-metadata');
    const details = el('div');
    details.append(el('div', 'Вариант: ' + (product.variant || 'не подтверждён')),
                   el('div', 'Цена: ' + (product.price || 'не получена')));
    metadata.append(details);
    if (product.sku) {
        const sku = el('div', undefined, 'product-sku');
        const number = el('button', product.sku);
        const copy = el('button', '⧉');
        copy.setAttribute('aria-label', 'Скопировать артикул');
        for (const button of [number, copy]) {
            button.type = 'button';
            button.title = 'Скопировать артикул';
            button.onclick = async () => {
                try {
                    await navigator.clipboard.writeText(product.sku);
                    button.title = 'Артикул скопирован';
                } catch (e) {
                    error(e);
                }
            };
        }
        sku.append('Артикул:', number, copy);
        metadata.append(sku);
    }
    const verdict = el('p', assessment.title, 'assessment ' + assessment.tone);
    verdict.title = assessment.note;
    info.append(el('span', marketName(market).toUpperCase(), 'market-badge'), title, metadata, verdict);
    box.append(photo(product.image, 'Фото недоступно', 'product-photo'), info);
    return box;
}

function showVariantCards(variants, disabled = false, productImage = null) {
    const grid = $('variant');
    grid.replaceChildren();
    const single = variants.length === 1;
    const all = {sku: '', title: 'Все', image: single ? productImage : null};
    for (const variant of single ? [all] : [all, ...variants]) {
        const option = el('label', undefined, 'variant-card');
        const radio = el('input');
        radio.type = 'radio';
        radio.name = 'variant';
        radio.value = variant.sku;
        radio.checked = !variant.sku;
        radio.disabled = disabled;
        option.append(radio, photo(variant.image, '', 'variant-photo'), el('span', variant.title, 'variant-title'));
        grid.append(option);
    }
    if (single) {
        grid.append(el('span', 'В карточке товара доступен только 1 вариант', 'single-variant-note'));
    }
}
function ring(value) {
    const ns = 'http://www.w3.org/2000/svg';
    const svg = document.createElementNS(ns, 'svg');
    const label = (value * 100).toFixed(1) + '%';
    svg.setAttribute('viewBox', '0 0 86 86');
    svg.setAttribute('class', 'ring');
    svg.setAttribute('role', 'img');
    svg.setAttribute('aria-label', label);
    for (const klass of value > 0 ? ['track', 'arc'] : ['track']) {
        const circle = document.createElementNS(ns, 'circle');
        for (const [k, v] of Object.entries({cx: 43, cy: 43, r: 36, fill: 'none', 'stroke-width': 8, class: klass})) {
            circle.setAttribute(k, v);
        }
        if (klass === 'arc') {
            circle.setAttribute('pathLength', '1');
            circle.setAttribute('stroke-dasharray', `${Math.min(1, value)} 1`);
            circle.setAttribute('transform', 'rotate(-90 43 43)');
        }
        svg.append(circle);
    }
    const text = document.createElementNS(ns, 'text');
    text.setAttribute('x', '43');
    text.setAttribute('y', '43');
    text.setAttribute('text-anchor', 'middle');
    text.setAttribute('dominant-baseline', 'central');
    text.setAttribute('class', 'ring-value');
    text.textContent = label;
    svg.append(text);
    return svg;
}
function tile(m,round=false){const d=el('div',undefined,'metric');d.append(metricHeading(m));const row=el('div',undefined,round&&m.value!=null?'ring-row '+tone(m):tone(m));if(round&&m.value!=null)row.append(ring(m.value));if(!round||m.value==null)row.append(el('strong',m.value==null?'н/д':number(m.percent?m.value*100:m.value)+(m.percent?'%':'')+(m.numerator!=null&&m.denominator!=null?` (${m.numerator}/${m.denominator})`:'')));d.append(row);if(m.percent&&m.value!=null&&!round){const p=el('progress',undefined,'bar '+tone(m));p.max=100;p.value=Math.max(0,Math.min(100,m.value*100));p.setAttribute('aria-label',m.title);d.append(p);}const qual=qualitative(m);if(qual)d.append(el('p',qual,'qual '+tone(m)));if(round&&m.numerator!=null&&m.denominator!=null)d.append(el('p',`${number(m.numerator)} из ${number(m.denominator)}`,'counts'));if(m.note)d.append(el('p',m.note,'note'));return d;}
function section(parent,title,metrics,missing,rings=false){if(!metrics.length)return;const grid=el('div',undefined,'metrics');for(const [i,m] of metrics.entries()){if(m.value==null||(m.percent&&m.value===0&&!(rings&&i<2))){missing.push({...m,title:title+' · '+m.title});continue;}grid.append(tile(m,rings&&i<2&&m.percent));}if(grid.childElementCount){if(title)parent.append(el('h3',title));parent.append(grid);}}
function render(report,view){const target=$('result');target.replaceChildren();if(report.warning)target.append(el('p',report.warning,'warning'));target.append(el('p',`${view.status} · версия алгоритма ${report.algorithm_version}`,'muted'));
for(const [i,c] of (report.cards||[]).entries()){const v=view.cards[i], card=el('article',undefined,'card'), missing=[];bindReviewButtons(v, i);card.append(productCard(v.product, report.marketplace, v.assessment));if(c.source==='synthetic')card.append(el('p','Демонстрационные данные — не реальные отзывы.','muted'));
section(card,'Основные показатели',(v.overview||[]).slice(0,2),missing,true);const counts=el('div',undefined,'metrics count-grid');for(const m of (v.overview||[]).slice(2))counts.append(tile(m));card.append(counts);
for(const g of v.groups||[]){const h=g.name?'Модель: '+g.name:'';const metrics=g.metrics||[];if(metrics[0]?.title==='Индекс оригинальности модели'){section(card,h,metrics.slice(0,1),missing,true);section(card,'',metrics.slice(1),missing);}else{section(card,h,metrics,missing);}if(g.reason)card.append(el('p',g.reason,'muted'));}
section(card,'Содержание отзывов',v.content||[],missing);card.append(el('p',v.method,'muted'));
const timing=el('div',undefined,'metric');timing.append(el('h4','Время работы задачи'),el('strong',duration(report.elapsed_seconds)),el('p','Получение отзывов: '+duration(report.collection_seconds),'note'),el('p','Анализ: '+duration(report.analysis_seconds),'note'));card.append(timing);
if(missing.length){const d=el('details');d.append(el('summary',`Метрики без соответствующих отзывов или данных (${missing.length})`));const grid=el('div',undefined,'metrics');for(const m of missing)grid.append(tile(m));d.append(grid);card.append(d);}
const d=el('details',undefined,'coverage');d.append(el('summary','Качество и охват сбора'),el('p',v.coverage||'Нет данных'),el('p',`Полный охват: ${c.exhausted?'подтверждён для источника':'не подтверждён'}`),el('p',`Отзывов в выборке: ${number(c.reviews)} · Вариантов: ${number(c.variants)}`));if(c.source_total!=null)d.append(el('p','Всего по источнику: '+number(c.source_total)));if(c.dated_reviews!=null)d.append(el('p','Отзывы с датами: '+number(c.dated_reviews)));card.append(d);target.append(card);}if(!report.cards?.length)target.append(el('p','Карточки не найдены.','panel'));}
async function refreshResources() {
    const wasReady = resources?.ready;
    resources = await api('/api/v1/runtime');
    $('ready').hidden = resources.ready;
    if (!resources.ready) {
        $('ready').textContent = 'Ресурсы недоступны';
        $('ready').className = 'pill not-ready';
    }
    const mode = {visible: 'видимое окно', headless: 'фоновый режим', disabled: 'отключён'}[resources.browser_mode];
    $('resource-details').textContent = `Chromium: ${mode}${resources.browser_mode !== 'disabled' ? (resources.browser_connected ? ' · подключён' : ' · не подключён') : ''} · ABSA: ${resources.absa_ready ? 'загружена' : 'не активна'} · MiniLM: ${resources.semantic_enabled ? (resources.semantic_ready ? 'загружен' : 'не готов') : 'отключён'}`;
    const pause = resources.wb_pause_seconds || 0;
    $('restriction').hidden = !pause;
    $('restriction').textContent = pause ? `Wildberries ограничил доступ (HTTP 498). До конца паузы ${pause} с.` : '';
    if (!wasReady && resources.ready && usesPreview() && !preview && !previewConsumed && previewInputValid()) {
        resetPreview({schedule: true});
    }
    updateSubmit();
}
function showStatisticsLoading() {
    const target = $('result');
    if (target.querySelector('.statistics-loading')) return;
    const loader = el('div', undefined, 'statistics-loading');
    loader.setAttribute('role', 'status');
    const spinner = el('span', undefined, 'statistics-spinner');
    spinner.setAttribute('aria-hidden', 'true');
    loader.append(spinner, el('span', 'Анализ отзывов…'));
    target.replaceChildren(loader);
}

async function refresh() {
    if (polling) return;
    polling = true;
    try {
        await refreshResources();
        const jobs = await api(base);
        if (jobs.length) compactAnalysisLayout();
        const list = $('jobs');
        list.replaceChildren();
        if (!jobs.some(job => job.id === selected)) {
            selected = jobs[0]?.id || null;
            loaded = null;
            saveState();
        }
        for (const job of jobs) {
            const button = el('button', undefined, job.id === selected ? 'job active' : 'job');
            button.append(el('strong', marketName(job.marketplace) + ' · ' + (states[job.status] || job.status)),
                          el('small', job.input || job.id.slice(0, 8)));
            button.onclick = () => {
                if (selected !== job.id) {
                    selected = job.id;
                    loaded = null;
                    saveState();
                    refresh();
                }
            };
            list.append(button);
        }
        if (!jobs.length) list.append(el('p', 'Нет задач', 'muted'));
        const job = jobs.find(item => item.id === selected);
        const running = Boolean(job && activeStates.includes(job.status));
        $('actions').hidden = !job?.has_result;
        $('status').textContent = job ? states[job.status] || job.status : 'Нет задачи';
        $('details').textContent = job?.message || job?.events?.at(-1) || '';
        $('events').textContent = (job?.events || []).join('\n');
        $('activity').hidden = !running;
        $('cancel').hidden = !job || !['pending', 'running'].includes(job.status);
        for (const format of ['json', 'html', 'xlsx']) {
            $(format).hidden = !job?.has_result;
            if (job?.has_result) $(format).href = base + '/' + job.id + '/export?format=' + format;
        }
        if (job?.has_result && loaded !== job.id) {
            showStatisticsLoading();
            const url = base + '/' + job.id;
            const [report, view] = await Promise.all([api(url + '/result'), api(url + '/dashboard')]);
            if (selected === job.id) {
                render(report, view);
                loaded = job.id;
            }
        } else if (running) {
            showStatisticsLoading();
            loaded = null;
        } else if (!job?.has_result) {
            const message = job?.message || (job ? 'Результат недоступен.' : 'Запустите анализ или выберите задачу текущего сеанса.');
            $('result').replaceChildren(el('div', message, 'panel empty'));
            loaded = null;
        }
    } catch (e) {
        error(e);
    } finally {
        polling = false;
    }
}

function collectionMode() {
    const capabilities = markets?.items.find(item => item.id === $('market').value)?.capabilities;
    if (markets?.headless_enabled && capabilities?.web_headless) return 'headless';
    if (markets?.live_enabled && capabilities?.web_http) return 'http';
    return 'demo';
}

function usesPreview() {
    return collectionMode() === 'headless' && $('market').value === 'wb';
}

function productInput() {
    return {marketplace: $('market').value, value: $('value').value.trim()};
}

function storedState() {
    try { return JSON.parse(sessionStorage.getItem(stateKey)) || {}; }
    catch { return {}; }
}

function saveState() {
    try {
        sessionStorage.setItem(stateKey, JSON.stringify({
            ...productInput(), selected, reviews: $('reviews').value,
            previewId: preview?.id || null, consumed: previewConsumed,
            variant: (preview?.ready || previewConsumed ? $('variant').querySelector('input:checked')?.value : preview?.sku) || '',
            variants: previewConsumed ? consumedVariants : [],
            productImage: previewConsumed ? consumedProductImage : null,
            expanded: document.body.classList.contains('expanded'),
        }));
    } catch { /* The active page still keeps its state when storage is disabled. */ }
}

function restoreState() {
    const savedState = storedState();
    if (markets.items.some(item => item.id === savedState.marketplace)) $('market').value = savedState.marketplace;
    if (typeof savedState.value === 'string') $('value').value = savedState.value;
    if (Number(savedState.reviews) >= 1 && Number(savedState.reviews) <= markets.max_reviews) $('reviews').value = savedState.reviews;
    selected = savedState.selected || null;
    previewConsumed = savedState.consumed === true;
    consumedVariants = previewConsumed && Array.isArray(savedState.variants) ? savedState.variants : [];
    consumedProductImage = previewConsumed ? savedState.productImage : null;
    $('variant-panel').hidden = !usesPreview();
    showVariantCards(consumedVariants, true, consumedProductImage);
    if (previewConsumed) {
        selectSavedVariant(savedState.variant);
        $('variant-status').textContent = 'Выбранный вариант передан в анализ.';
    }
    if (usesPreview() && previewInputValid() && savedState.previewId) {
        preview = {id: savedState.previewId, ready: false, restoring: true, sku: savedState.variant};
        $('variant-status').textContent = 'Восстановление вариантов товара…';
    }
    setExpanded(savedState.expanded === true);
    updateMarketButtons();
}

function compactAnalysisLayout() {
    if (document.body.classList.contains('compact')) return;
    $('sidebar').prepend($('input-panel'));
    $('sidebar').hidden = false;
    document.body.classList.add('compact');
}

function previewInputValid() {
    return /^(?:[0-9]+|https:\/\/)/i.test(productInput().value);
}

async function releasePreview(id) {
    try { await fetch(`${previewBase}/${id}`, {method: 'DELETE'}); }
    catch { /* The next preview replaces the previous one on the server. */ }
}

function resetPreview({schedule = false, consumed = false} = {}) {
    clearTimeout(previewTimer);
    const generation = ++previewGeneration;
    if (preview?.id && !consumed) void releasePreview(preview.id);
    consumedVariants = consumed ? preview?.variants || [] : [];
    consumedProductImage = consumed ? preview?.productImage || null : null;
    preview = null;
    previewConsumed = consumed;
    $('variant-panel').hidden = !usesPreview();
    if (consumed) {
        for (const radio of $('variant').querySelectorAll('input')) radio.disabled = true;
    } else {
        showVariantCards([], true);
    }
    $('variant-status').textContent = consumed ? 'Выбранный вариант передан в анализ.' : '';
    updateSubmit();
    saveState();
    if (schedule && usesPreview() && resources?.ready && previewInputValid()) {
        $('variant-status').textContent = 'Загрузка вариантов товара…';
        previewTimer = setTimeout(() => startPreview(generation), 450);
    }
}

function startPreview(generation) {
    openingPreview = openingPreview.then(async () => {
        if (generation !== previewGeneration || !usesPreview() || !previewInputValid()
                || !resources?.ready || submitting) return;
        const current = {id: null, ready: false};
        preview = current;
        $('variant-status').textContent = 'Загрузка вариантов товара…';
        updateSubmit();
        try {
            const state = await api(previewBase, productInput());
            if (preview !== current) {
                await releasePreview(state.id);
                return;
            }
            current.id = state.id;
            saveState();
            showVariants(current, state);
        } catch (e) {
            if (preview === current) previewFailed(e);
        }
    });
}

function showVariants(current, state) {
    if (current.ready) return;
    if (state.variants === null) {
        if (state.message) $('variant-status').textContent = state.message;
        return;
    }
    current.ready = true;
    current.variants = state.variants;
    current.productImage = state.product_image;
    showVariantCards(state.variants, false, current.productImage);
    selectSavedVariant(current.sku);
    let message = '';
    if (state.variants.length > 1) message = `Варианты загружены (${state.variants.length}). Можно начать анализ.`;
    if (!state.variants.length) message = 'Доступен общий пул отзывов. Можно начать анализ.';
    $('variant-status').textContent = message;
    updateSubmit();
    saveState();
}

function selectSavedVariant(sku) {
    if (!sku) return;
    const radio = [...$('variant').querySelectorAll('input')].find(input => input.value === sku);
    if (radio) radio.checked = true;
}

function previewFailed(e) {
    resetPreview();
    $('variant-status').textContent = e.message;
}

async function checkPreview() {
    const current = preview;
    if (!current?.id || current.ready || current.checking || submitting) return;
    current.checking = true;
    try {
        const state = await api(`${previewBase}/${current.id}`);
        if (preview === current && !submitting) showVariants(current, state);
    } catch (e) {
        if (preview === current && !submitting) {
            if (e.status === 404 && current.restoring) resetPreview({schedule: true});
            else previewFailed(e);
        }
    } finally {
        current.checking = false;
    }
}

$('form').onsubmit = async e => {
    e.preventDefault();
    if ($('submit').disabled) return;
    const current = preview;
    submitting = true;
    $('error').textContent = '';
    updateSubmit();
    const mode = collectionMode();
    const body = {...productInput(), live: mode !== 'demo',
        collection_mode: mode === 'demo' ? 'http' : mode,
        card_limit: Number($('cards').value), review_limit: Number($('reviews').value)};
    if (usesPreview()) {
        body.preview_id = current.id;
        body.variant_sku = $('variant').querySelector('input:checked')?.value || null;
    }
    try {
        const job = await api(base, body);
        compactAnalysisLayout();
        if (current && preview === current) resetPreview({consumed: true});
        selected = job.id;
        loaded = null;
        showStatisticsLoading();
        saveState();
        await refresh();
    } catch (e) {
        error(e);
    } finally {
        submitting = false;
        updateSubmit();
    }
};
$('cancel').onclick=async()=>{try{await api(`${base}/${selected}/cancel`,{});await refresh();}catch(e){error(e);}};
$('clear').onclick=async()=>{try{await api(`${base}/clear`,{});await refresh();}catch(e){error(e);}};
function updateSubmit() {
    const blocked = submitting || !resources?.ready || !productInput().value;
    $('submit').disabled = blocked || (usesPreview() && !preview?.ready);
}
function updateMarketButtons() {
    for (const button of $('market-buttons').children) {
        button.setAttribute('aria-pressed', String(button.dataset.market === $('market').value));
    }
}
$('market').onchange = () => {
    updateMarketButtons();
    resetPreview({schedule: true});
};
$('value').oninput = () => resetPreview({schedule: true});
$('variant').onchange = saveState;
$('reviews').oninput = saveState;
$('increase').onclick = () => { $('reviews').stepUp(); saveState(); };
$('decrease').onclick = () => { $('reviews').stepDown(); saveState(); };
function setExpanded(on) {
    document.body.classList.toggle('expanded', on);
    $('expand').textContent = on ? 'Свернуть статистику' : 'Развернуть статистику';
    $('expand').setAttribute('aria-pressed', String(on));
}
$('expand').onclick = () => { setExpanded(!document.body.classList.contains('expanded')); saveState(); };
function setTheme(dark){document.documentElement.dataset.theme=dark?'dark':'light';$('theme').textContent=dark?'Светлая тема':'Тёмная тема';$('theme').setAttribute('aria-pressed',String(dark));try{localStorage.setItem('reviewlens-theme',dark?'dark':'light');}catch{ /* storage may be disabled */ }}
$('theme').onclick=()=>setTheme(document.documentElement.dataset.theme!=='dark');let saved=null;try{saved=localStorage.getItem('reviewlens-theme');}catch{ /* storage may be disabled */ }setTheme(saved?saved==='dark':matchMedia('(prefers-color-scheme: dark)').matches);
(async () => {
    try {
        markets = await api('/api/v1/marketplaces');
        for (const item of markets.items) {
            $('market').add(new Option(marketName(item.id), item.id));
            const button = el('button', marketName(item.id), 'market-button');
            button.type = 'button';
            button.dataset.market = item.id;
            button.onclick = () => {
                $('market').value = item.id;
                $('market').onchange();
            };
            $('market-buttons').append(button);
        }
        if (collectionMode() === 'demo' && !$('value').value) $('value').value = 'Demo headphones';
        $('cards').max = markets.max_cards;
        $('reviews').max = markets.max_reviews;
        $('reviews').value = Math.min(200, markets.max_reviews);
        restoreState();
        await refresh();
        await checkPreview();
        setInterval(refresh, 2000);
        setInterval(checkPreview, 750);
    } catch (e) {
        error(e);
    }
})();
