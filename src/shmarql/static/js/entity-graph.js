/* Entity graph view: the "Graph" tab on the entity page.
 *
 * Draws the entity's neighbourhood from /entity/graph.json with Cytoscape.js, which is
 * loaded on first use so the table view stays as fast as before. Clicking a resource adds
 * its neighbourhood to the graph; double-clicking opens its entity page. Blank nodes are
 * collapsed into path edges ("p1 › p2") unless "Show blank nodes" is checked.
 */
(function () {
    'use strict';

    var CYTOSCAPE_SRC = '/static/vendor/cytoscape/cytoscape.min.js';

    // A data URI with a dot inside a ring; colour checked so nothing else reaches the SVG.
    function ringDot(color) {
        var c = /^#[0-9a-fA-F]{6}$/.test(color || '') ? color : '#9aa0a6';
        var svg = '<svg xmlns="http://www.w3.org/2000/svg" width="20" height="20" viewBox="0 0 20 20">' +
            '<circle cx="10" cy="10" r="8.6" fill="#ffffff" stroke="' + c + '" stroke-width="1.6"/>' +
            '<circle cx="10" cy="10" r="4.2" fill="' + c + '"/></svg>';
        return 'data:image/svg+xml;utf8,' + encodeURIComponent(svg);
    }

    var STYLE = [
        { selector: 'node', style: {
            'label': 'data(label)', 'font-size': 10, 'color': '#24292f',
            'text-valign': 'bottom', 'text-margin-y': 4,
            'text-wrap': 'ellipsis', 'text-max-width': 150,
            'text-background-color': '#ffffff', 'text-background-opacity': 0.75,
            'text-background-padding': 1,
            'width': 18, 'height': 18, 'background-color': '#6262a5'
        } },
        { selector: 'node[color]', style: { 'background-color': 'data(color)' } },
        { selector: 'node[shape]', style: { 'shape': 'data(shape)' } },
        { selector: 'node[?centre]', style: {
            'width': 30, 'height': 30, 'background-color': '#233f86', 'shape': 'ellipse',
            'border-width': 3, 'border-color': '#f0b429', 'font-weight': 'bold', 'font-size': 12
        } },
        { selector: 'node[kind = "literal"]', style: {
            'width': 9, 'height': 9, 'background-color': '#111111', 'font-size': 9
        } },
        { selector: 'node[kind = "blank"]', style: {
            'width': 12, 'height': 12, 'background-color': '#c4c8cc', 'color': '#667085'
        } },
        // "+N" nodes: a dot inside a ring, both in the owner's colour (an SVG image).
        { selector: 'node[kind = "more"]', style: {
            'shape': 'ellipse', 'width': 18, 'height': 18,
            'background-opacity': 0, 'border-width': 0,
            'background-image': function (node) { return ringDot(node.data('color')); },
            'background-fit': 'contain', 'background-clip': 'none',
            'color': '#667085', 'font-size': 9
        } },
        { selector: 'node.expanded', style: { 'border-width': 2, 'border-color': '#233f86' } },
        // Clickable nodes (not yet expanded, or a "+N" that can load more): a soft halo in
        // their own colour, stronger on hover.
        { selector: 'node.expandable', style: {
            'underlay-color': '#6262a5', 'underlay-opacity': 0.22,
            'underlay-padding': 5, 'underlay-shape': 'ellipse'
        } },
        { selector: 'node.expandable[color]', style: { 'underlay-color': 'data(color)' } },
        { selector: 'node.expandable.hover', style: { 'underlay-opacity': 0.45, 'underlay-padding': 7 } },
        // after .expanded, so a hollow node keeps its coloured ring
        { selector: 'node[?hollow][!centre]', style: {
            'background-color': '#ffffff', 'border-width': 2, 'border-color': 'data(color)'
        } },
        { selector: 'node.loading', style: { 'opacity': 0.4 } },
        { selector: 'node:selected', style: { 'overlay-color': '#2f54b2', 'overlay-opacity': 0.2 } },
        { selector: 'edge', style: {
            'width': 1.2, 'curve-style': 'bezier',
            'line-color': '#b8c0cc', 'target-arrow-color': '#b8c0cc',
            'target-arrow-shape': 'triangle', 'arrow-scale': 0.8,
            'label': '', 'font-size': 8, 'color': '#667085',
            'text-rotation': 'autorotate',
            'text-background-color': '#ffffff', 'text-background-opacity': 0.8,
            'text-background-padding': 1
        } },
        { selector: 'edge[view = "collapsed"], edge[?via_blank]', style: { 'line-style': 'dashed' } },
        { selector: 'edge.show-label', style: { 'label': 'data(label)' } },
        // hovering a node fades everything but the node and its direct neighbours
        { selector: '.faded', style: { 'opacity': 0.15 } },
        { selector: '.hidden', style: { 'display': 'none' } }
    ];

    var view = document.getElementById('entity-graph-view');
    if (!view) return;

    var tabs = document.querySelectorAll('.entity-view-tab');
    var tableParts = document.querySelectorAll('[data-table-part]');
    var canvas = document.getElementById('entity-graph-canvas');
    var stage = view.querySelector('.entity-graph-stage');
    var busyBadge = view.querySelector('.entity-graph-busy');
    var info = view.querySelector('.entity-graph-info');
    var legend = view.querySelector('.entity-graph-legend');
    var statusLine = view.querySelector('.entity-graph-status');
    var showBlank = document.getElementById('graph-show-blank');
    var showLiterals = document.getElementById('graph-show-literals');
    var showAllLiterals = document.getElementById('graph-show-all-literals');
    var tidyButton = document.getElementById('graph-tidy');
    var exportButton = document.getElementById('graph-export');
    var edgeLabelsAlways = view.dataset.edgeLabels === 'always';
    var hoveredNode = null;
    var selectedNode = null;
    var fitButton = document.getElementById('graph-fit');
    var resetButton = document.getElementById('graph-reset');
    var maxTotalNodes = parseInt(view.dataset.maxTotalNodes, 10) || 1000;
    var text = JSON.parse(view.dataset.text || '{}');

    var cy = null;
    var loading = null;
    var expanded = {};
    var initialData = null;
    var legendStyles = [];  // legend entries in the order the server gives them
    var FIXED_SWATCHES = {
        centre: { background: '#233f86', border: '3px solid #f0b429' },
        expandable: { background: '#6262a5', shadow: '0 0 0 4px rgba(98, 98, 165, 0.3)' },
        literal: { background: '#111111' },
        blank: { background: '#c4c8cc' },
        more: { background: 'radial-gradient(circle, #667085 0 30%, #ffffff 34%)', border: '1.5px solid #667085' }
    };

    function setStatus(message) {
        statusLine.textContent = message || '';
    }

    function loadScript(src) {
        return new Promise(function (resolve, reject) {
            if (window.cytoscape) return resolve();
            var script = document.createElement('script');
            script.src = src;
            script.onload = function () { resolve(); };
            script.onerror = function () { reject(new Error(src)); };
            document.head.appendChild(script);
        });
    }

    // -- busy indicator: an hourglass badge and the busy cursor while any request runs -----
    var pending = 0;

    function setBusy(delta) {
        pending = Math.max(0, pending + delta);
        stage.classList.toggle('is-busy', pending > 0);
        busyBadge.hidden = pending === 0;
    }

    function fetchGraph(url) {
        setBusy(1);
        return fetch(url, { headers: { Accept: 'application/json' } }).then(function (response) {
            return response.json().catch(function () { return {}; }).then(function (body) {
                if (!response.ok) throw new Error(body.error || response.statusText);
                return body;
            });
        }).finally(function () { setBusy(-1); });
    }

    // The clicked node shows an hourglass before its label until its data arrives.
    function markLoading(node) {
        node.addClass('loading');
        node.data('saved_label', node.data('label'));
        node.data('label', '\u231B ' + node.data('label'));
        node.removeClass('expandable hover');
    }

    function unmarkLoading(node) {
        if (node.removed()) return;
        node.removeClass('loading');
        if (node.data('saved_label') != null) node.data('label', node.data('saved_label'));
        node.data('saved_label', null);
        node.toggleClass('expandable', isExpandable(node));
    }

    function limitStatus(data) {
        setStatus(data.node_limit_reached ? text.limit : '');
    }

    function moreLabel(count) {
        return (text.more_label || '+{count}').replace('{count}', count);
    }

    function atTotalLimit() {
        return cy.nodes().length >= maxTotalNodes;
    }

    // -- adding data ------------------------------------------------------------------------
    // Returns the number of nodes left out because the graph reached maxTotalNodes.
    // Adds the response's new nodes and edges. With `around` (an expansion), new nodes start
    // at that node and the caller places them; without it, the whole graph is laid out.
    // maxNew (optional): add at most this many new nodes, in the server's order.
    // Returns { skipped: nodes left out at the total cap, nodes: the new nodes }.
    function merge(data, around, maxNew) {
        var skipped = 0;
        var added = 0;
        var newNodes = cy.collection();
        (data.legend || []).forEach(function (entry) {
            var known = legendStyles.some(function (e) { return e.key === entry.key; });
            if (!known) legendStyles.push(entry);
        });
        cy.batch(function () {
            data.elements.nodes.forEach(function (node) {
                if (cy.getElementById(node.data.id).nonempty()) return;
                if (around && atTotalLimit()) { skipped += 1; return; }
                if (maxNew !== undefined && added >= maxNew) return;
                if (around) node.data.centre = false;  // only the page's entity is the centre
                if (node.data.kind === 'more') {
                    node.data.label = moreLabel(node.data.count);
                    // the page's entity is drawn blue, so its "+N" nodes are blue too
                    if (initialData && node.data.owner === initialData.centre) node.data.color = '#233f86';
                }
                var element = cy.add({ group: 'nodes', data: node.data });
                if (around) element.position(around.position());
                newNodes = newNodes.union(element);
                added += 1;
            });
            data.elements.edges.forEach(function (edge) {
                if (cy.getElementById(edge.data.id).nonempty()) return;
                var d = edge.data;
                if (cy.getElementById(d.source).empty() || cy.getElementById(d.target).empty()) return;
                cy.add({ group: 'edges', data: d });
            });
        });
        applyFilters();
        if (!around) runLayout();
        return { skipped: skipped, nodes: newNodes };
    }

    // -- placing an expansion: the node moves outward, its new neighbours fan out around it ----
    var GLIDE = { duration: 350, easing: 'ease-out' };

    function unit(dx, dy) {
        var length = Math.sqrt(dx * dx + dy * dy);
        return length < 1 ? { x: 1, y: 0 } : { x: dx / length, y: dy / length };
    }

    // Direction from the page's entity (or the middle of the graph) towards `node`.
    function outwardFrom(node) {
        var centre = initialData ? cy.getElementById(initialData.centre) : cy.collection();
        var from = centre.nonempty() && centre.id() !== node.id()
            ? centre.position()
            : cy.nodes().not(node).boundingBox();
        if (from.x1 !== undefined) from = { x: (from.x1 + from.x2) / 2, y: (from.y1 + from.y2) / 2 };
        var p = node.position();
        return unit(p.x - from.x, p.y - from.y);
    }

    // Fan `nodes` around `owner` on the side facing `outward` (a full circle when there is
    // only an owner), gliding there from where they start.
    function fanOut(owner, nodes, outward, target) {
        var count = nodes.length;
        if (!count) return;
        var origin = target || owner.position();
        var radius = 70 + 7 * Math.min(count, 30);
        var base = Math.atan2(outward.y, outward.x);
        var span = count === 1 ? 0 : Math.min(Math.PI * 1.6, 0.5 * count);
        nodes.forEach(function (node, i) {
            var angle = count === 1 ? base : base - span / 2 + span * i / (count - 1);
            node.animate({ position: {
                x: origin.x + radius * Math.cos(angle),
                y: origin.y + radius * Math.sin(angle)
            } }, GLIDE);
        });
    }

    function placeExpansion(node, nodes) {
        var outward = outwardFrom(node);
        var p = node.position();
        var push = 90 + 6 * Math.min(nodes.length, 30);
        var target = { x: p.x + outward.x * push, y: p.y + outward.y * push };
        node.animate({ position: target }, GLIDE);
        fanOut(node, nodes, outward, target);
        cy.animate({ center: { eles: node } }, GLIDE);
    }

    function placePage(bubble, nodes) {
        var owner = cy.getElementById(bubble.data('owner'));
        var b = bubble.position();
        var outward = owner.nonempty()
            ? unit(b.x - owner.position().x, b.y - owner.position().y)
            : outwardFrom(bubble);
        fanOut(bubble, nodes, outward, b);
    }

    // A literal brought by the page's own entity (not by an expansion).
    function fromPageEntity(node) {
        return !initialData || node.data('origin') === initialData.centre;
    }

    // Edge labels: on every edge, or only on the hovered and the selected node's edges.
    function refreshEdgeLabels() {
        cy.batch(function () {
            if (edgeLabelsAlways) {
                cy.edges().addClass('show-label');
                return;
            }
            cy.edges().removeClass('show-label');
            [hoveredNode, selectedNode].forEach(function (node) {
                if (node && !node.removed()) node.connectedEdges().addClass('show-label');
            });
        });
    }

    function isExpandable(node) {
        if (node.hasClass('loading')) return false;
        if (node.data('kind') === 'uri') return !expanded[node.id()] && !!node.data('graph_href');
        return node.data('kind') === 'more' && !!node.data('page_href');
    }

    function refreshExpandable() {
        cy.batch(function () {
            cy.nodes().forEach(function (node) { node.toggleClass('expandable', isExpandable(node)); });
        });
    }

    function applyFilters() {
        refreshExpandable();
        var blank = showBlank.checked;
        var literals = showLiterals.checked;
        var allLiterals = showAllLiterals.checked;
        cy.batch(function () {
            cy.nodes().forEach(function (node) {
                var kind = node.data('kind');
                var hide = (kind === 'blank' && !blank && !node.data('leaf')) ||
                    (kind === 'literal' && (!literals || (!allLiterals && !fromPageEntity(node))));
                node.toggleClass('hidden', hide);
            });
            cy.edges().forEach(function (edge) {
                var edgeView = edge.data('view');
                var hide = (edgeView === 'expanded' && !blank) ||
                    (edgeView === 'collapsed' && blank) ||
                    edge.source().hasClass('hidden') || edge.target().hasClass('hidden');
                edge.toggleClass('hidden', hide);
            });
            // A "+N" node is shown only while one of its edges is.
            cy.nodes('[kind = "more"]').forEach(function (node) {
                node.toggleClass('hidden', node.connectedEdges().not('.hidden').empty());
            });
        });
        renderLegend();
        refreshEdgeLabels();
    }

    // -- the legend: only what is on screen ----------------------------------------------------
    // CSS for the node shapes of the styles file (graph_styles.SHAPES).
    var SHAPE_CSS = {
        'ellipse': { radius: '50%' },
        'round-rectangle': { radius: '3px' },
        'rectangle': { radius: '0' },
        'hexagon': { radius: '0', clip: 'polygon(25% 6%, 75% 6%, 100% 50%, 75% 94%, 25% 94%, 0 50%)' },
        'diamond': { radius: '0', clip: 'polygon(50% 0, 100% 50%, 50% 100%, 0 50%)' },
        'triangle': { radius: '0', clip: 'polygon(50% 0, 100% 100%, 0 100%)' }
    };

    function styleSwatch(entry) {
        var shape = SHAPE_CSS[entry.shape] || SHAPE_CSS.ellipse;
        return {
            background: entry.hollow ? '#ffffff' : entry.color,
            border: entry.hollow ? '2px solid ' + entry.color : null,
            radius: shape.radius,
            clip: shape.clip
        };
    }

    function legendItem(label, swatch, title) {
        var item = add(legend, 'span', null, 'entity-graph-legend-item');
        var dot = add(item, 'span', null, 'entity-graph-swatch');
        dot.style.background = swatch.background;
        if (swatch.border) dot.style.border = swatch.border;
        if (swatch.radius) dot.style.borderRadius = swatch.radius;
        if (swatch.clip) dot.style.clipPath = swatch.clip;
        if (swatch.shadow) dot.style.boxShadow = swatch.shadow;
        add(item, 'span', label);
        if (title) item.title = title;
    }

    function renderLegend() {
        var visible = cy.nodes().not('.hidden');
        var used = {};
        visible.forEach(function (node) {
            if (node.data('style') && !node.data('centre')) used[node.data('style')] = true;
        });
        legend.textContent = '';
        legendItem(text.legend_centre, FIXED_SWATCHES.centre);
        if (visible.filter('.expandable').nonempty()) {
            legendItem(text.legend_expandable, FIXED_SWATCHES.expandable);
        }
        legendStyles.forEach(function (entry) {
            if (used[entry.key]) legendItem(entry.label, styleSwatch(entry), entry.iri);
        });
        ['literal', 'blank', 'more'].forEach(function (kind) {
            if (visible.filter('[kind = "' + kind + '"]').nonempty()) {
                legendItem(kind === 'more' ? text.legend_more : text['kind_' + kind], FIXED_SWATCHES[kind]);
            }
        });
    }

    function runLayout(animate) {
        cy.elements().not('.hidden').layout({
            name: 'cose', animate: !!animate, animationDuration: 400,
            randomize: false, fit: true, padding: 30,
            nodeRepulsion: function () { return 9000; },
            idealEdgeLength: function () { return 90; }
        }).run();
    }

    // -- "+N" nodes: the next page of one group (parent, predicate, direction) -------------
    function shownInGroup(group) {
        return cy.edges().filter(function (edge) {
            var d = edge.data();
            if (d.direction !== group.direction || d.predicates.length !== 1 ||
                d.predicates[0] !== group.predicate) return false;
            var outgoing = group.direction === 'out';
            if ((outgoing ? d.source : d.target) !== group.parent) return false;
            return (outgoing ? edge.target() : edge.source()).data('kind') !== 'more';
        }).length;
    }

    function loadPage(node) {
        if (node.hasClass('loading')) return;
        if (atTotalLimit()) {
            setStatus(text.total_limit);
            return;
        }
        var group = {
            parent: node.data('owner'),
            predicate: node.data('predicates')[0],
            direction: node.data('direction')
        };
        var offset = shownInGroup(group);
        markLoading(node);
        setStatus(text.loading);
        fetchGraph(node.data('page_href') + '&offset=' + offset).then(function (data) {
            var result = merge(data, node, data.page.page_size);
            var skipped = result.skipped;
            placePage(node, result.nodes);
            var remaining = data.page.total - shownInGroup(group);
            if (remaining > 0) {
                unmarkLoading(node);
                node.data({ count: remaining, label: moreLabel(remaining) });
                showInfo(node);
            } else {
                node.remove();
                clearInfo();
            }
            applyFilters();
            setStatus(skipped ? text.total_limit : '');
        }).catch(function (error) {
            unmarkLoading(node);
            setStatus(text.error + ' ' + error.message);
        });
    }

    function expand(node) {
        if (atTotalLimit()) {
            setStatus(text.total_limit);
            return;
        }
        expanded[node.id()] = true;
        markLoading(node);
        setStatus(text.loading);
        fetchGraph(node.data('graph_href')).then(function (data) {
            var result = merge(data, node);
            var skipped = result.skipped;
            placeExpansion(node, result.nodes);
            node.addClass('expanded');
            if (skipped) setStatus(text.total_limit);
            else limitStatus(data);
        }).catch(function (error) {
            expanded[node.id()] = false;
            setStatus(text.error + ' ' + error.message);
        }).then(function () {
            unmarkLoading(node);
        });
    }

    // -- the info panel (text only: labels and values come from the data) ------------------
    function add(parent, tag, content, className) {
        var element = document.createElement(tag);
        if (content) element.textContent = content;
        if (className) element.className = className;
        parent.appendChild(element);
        return element;
    }

    // The resource's image (edm:ProvidedCHO by default), linked to the full image.
    function addThumbnail(url, label) {
        if (!/^https?:\/\//i.test(url || '')) return;
        var link = add(info, 'a', null, 'entity-graph-thumbnail');
        link.href = url;
        link.target = '_blank';
        link.rel = 'noopener noreferrer';
        var image = add(link, 'img');
        image.alt = label || '';
        image.loading = 'lazy';
        image.referrerPolicy = 'no-referrer';
        image.onerror = function () { link.remove(); };
        image.src = url;
    }

    function showInfo(node) {
        var data = node.data();
        info.textContent = '';
        if (data.thumbnail) addThumbnail(data.thumbnail, data.label);
        add(info, 'p', text['kind_' + data.kind], 'entity-graph-kind');
        add(info, 'p', data.kind === 'literal' ? data.value : data.label, 'entity-graph-label');
        if (data.uri || data.node) add(info, 'p', data.uri || data.node, 'entity-graph-uri');
        if (data.types && data.types.length) {
            add(info, 'p', data.types.map(function (t) { return t.short; }).join(', '),
                'entity-graph-types');
        }
        if (data.kind === 'literal' && (data.language || data.datatype)) {
            add(info, 'p', data.language ? '@' + data.language : '^^' + data.datatype,
                'entity-graph-muted');
        }
        if (data.kind === 'more') {
            add(info, 'p', (text.more || '').replace('{count}', data.count));
            if (data.page_href) add(info, 'p', text.more_page, 'entity-graph-muted');
        }
        if (data.href) {
            var link = add(add(info, 'p'), 'a', text.open);
            link.href = data.href;
        }
    }

    function clearInfo() {
        info.textContent = '';
        add(info, 'p', text.select, 'entity-graph-muted');
    }

    // -- setup --------------------------------------------------------------------------------
    function init() {
        if (loading) return loading;
        setStatus(text.loading);
        loading = Promise.all([
            loadScript(CYTOSCAPE_SRC),
            fetchGraph(view.dataset.graphUrl)
        ]).then(function (results) {
            var data = results[1];
            cy = window.cytoscape({
                container: canvas, style: STYLE, minZoom: 0.2, maxZoom: 3
            });
            initialData = data;
            expanded[data.centre] = true;
            merge(JSON.parse(JSON.stringify(data)), null);
            cy.on('tap', 'node', function (event) {
                var node = event.target;
                showInfo(node);
                if (node.data('kind') === 'uri' && !expanded[node.id()] && node.data('graph_href')) {
                    expand(node);
                } else if (node.data('kind') === 'more' && node.data('page_href')) {
                    loadPage(node);
                }
            });
            cy.on('dbltap', 'node[kind = "uri"]', function (event) {
                var href = event.target.data('href');
                if (href) window.location.href = href;
            });
            cy.on('tap', function (event) {
                if (event.target === cy) clearInfo();
            });
            cy.on('mouseover', 'node', function (event) {
                var node = event.target;
                hoveredNode = node;
                cy.elements().not(node.closedNeighborhood()).addClass('faded');
                refreshEdgeLabels();
                if (!node.hasClass('expandable')) return;
                node.addClass('hover');
                canvas.style.cursor = 'pointer';
            });
            cy.on('mouseout', 'node', function (event) {
                hoveredNode = null;
                cy.elements().removeClass('faded');
                refreshEdgeLabels();
                event.target.removeClass('hover');
                canvas.style.cursor = '';
            });
            cy.on('mouseover', 'edge', function (event) { event.target.addClass('show-label'); });
            cy.on('mouseout', 'edge', function () { refreshEdgeLabels(); });
            cy.on('select', 'node', function (event) {
                selectedNode = event.target;
                refreshEdgeLabels();
            });
            cy.on('unselect', 'node', function () {
                selectedNode = null;
                refreshEdgeLabels();
            });
            limitStatus(data);
        }).catch(function (error) {
            loading = null;  // let the next visit of the tab try again
            setStatus(text.error + ' ' + error.message);
        });
        return loading;
    }

    function showView(name, updateHash) {
        tabs.forEach(function (tab) {
            var active = tab.dataset.view === name;
            tab.classList.toggle('active', active);
            tab.setAttribute('aria-selected', active ? 'true' : 'false');
        });
        tableParts.forEach(function (part) { part.hidden = name === 'graph'; });
        view.hidden = name !== 'graph';
        if (updateHash) {
            var url = location.pathname + location.search + (name === 'graph' ? '#graph' : '');
            history.replaceState(null, '', url);
        }
        if (name === 'graph') {
            init().then(function () { if (cy) { cy.resize(); cy.fit(undefined, 30); } });
        }
    }

    tabs.forEach(function (tab) {
        tab.addEventListener('click', function () { showView(tab.dataset.view, true); });
    });
    tidyButton.addEventListener('click', function () { if (cy) runLayout(true); });
    // 4. export: the whole graph as a PNG at twice the screen resolution
    exportButton.addEventListener('click', function () {
        if (!cy) return;
        var centre = initialData ? cy.getElementById(initialData.centre) : cy.collection();
        var name = (centre.nonempty() && centre.data('label')) || 'graph';
        var link = document.createElement('a');
        link.href = cy.png({ full: true, scale: 2, bg: '#ffffff', output: 'base64uri' });
        link.download = name.replace(/[^\w\-]+/g, '_').slice(0, 60) + '-graph.png';
        document.body.appendChild(link);
        link.click();
        link.remove();
    });
    [showBlank, showLiterals, showAllLiterals].forEach(function (box) {
        box.addEventListener('change', function () {
            if (!cy) return;
            applyFilters();
            runLayout();
        });
    });
    fitButton.addEventListener('click', function () { if (cy) cy.fit(undefined, 30); });
    resetButton.addEventListener('click', function () {
        if (!cy || !initialData) return;
        cy.elements().remove();
        legendStyles = [];
        expanded = {};
        expanded[initialData.centre] = true;
        merge(JSON.parse(JSON.stringify(initialData)), null);
        clearInfo();
        limitStatus(initialData);
    });

    if (location.hash === '#graph') showView('graph', false);
})();
