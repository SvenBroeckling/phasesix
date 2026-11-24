// A card shows for the chosen filters when it has each of their values (data-filter-<param>,
// card_filter_attrs). The card's own value can hold several of a filter, space-separated
// (CardFilter); then it matches as soon as one of them is the chosen one. Outside the ready
// callback, so the node test of this rule (js_tests) can call it without a page around it.
function card_matches_filters(card, chosen) {
    for (let param in chosen) {
        let values = (card.getAttribute('data-filter-' + param) || '').split(' ')
        if (!values.includes(chosen[param])) return false
    }
    return true
}

$(function () {
    let timer = null
    let body = $('body')


    // Hides the categories without a visible card. The open tab stays while it still shows a card;
    // otherwise the first category with one opens. The phone's category button names it.
    function updateTabs() {
        $('.searchable-object-card-list-tab-pane').each(function (index) {
            let elem = $(this)
            let ct = elem.find('.searchable-object-card:not(.d-none)')
            elem.toggleClass('d-none', ct.length === 0)
            $(elem.data('rel')).toggleClass('d-none', ct.length === 0)
        })
        let open = $('li.searchable-object-card-list-nav-item a.active').first()
        let openPane = open.length ? $(open.attr('href')) : $()
        let keep = open.length && !open.closest('li').hasClass('d-none')
            && openPane.find('.searchable-object-card:not(.d-none)').length > 0
        let link = keep ? open : $('li.searchable-object-card-list-nav-item.category-item:not(.d-none):first').find('a')
        if (!link.length) return
        if (!link.hasClass('active')) link.tab('show')
        $('.btn-searchable-object-card-list-mobile-nav-toggle').text(link.text().trim())
    }

    // The chosen value of each filter (portal/_card_filters.html), "" for any.
    function chosenFilters(list) {
        let chosen = {}
        list.find('[data-card-filters]').find('select, input:checked').each(function () {
            if (this.value !== '') chosen[this.name] = this.value
        })
        return chosen
    }

    // A card shows when its text holds the search and it has every chosen filter value.
    function applyFilters(list) {
        let q = (list.find('.search-objects-input').val() || '').trim().toLowerCase()
        let chosen = chosenFilters(list)
        let cards = list.find('.searchable-object-card')
        let shown = 0
        cards.each(function () {
            // Plain text, not a pattern: "(" or "+" in a name must not break the filter.
            let match = (!q || this.textContent.toLowerCase().includes(q))
                && card_matches_filters(this, chosen)
            this.classList.toggle('d-none', !match)
            if (match) shown += 1
        })
        updateTabs()
        let narrowed = q !== '' || Object.keys(chosen).length > 0
        list.find('[data-card-filters-empty]').prop('hidden', !(narrowed && cards.length > 0 && shown === 0))
    }

    function listOf(element) {
        let list = $(element).closest('.searchable-object-card-list')
        return list.length ? list : $(document)
    }

    body.on('keyup', '.search-objects-input', function (e) {
        let list = listOf(this)
        if (timer) clearTimeout(timer)
        timer = setTimeout(function () {
            applyFilters(list)
        }, 10)
    })

    body.on('change', '[data-card-filters] select, [data-card-filters] input', function () {
        applyFilters(listOf(this))
    })

    // The filters live in a form only to group their radios; Enter never submits it.
    body.on('submit', '[data-card-filters]', function (e) {
        e.preventDefault()
    })

    body.on('click', '[data-card-filters-clear]', function () {
        let list = listOf(this)
        list.find('.search-objects-input').val('')
        let form = list.find('[data-card-filters]').get(0)
        if (form) form.reset()
        applyFilters(list)
        list.find('.search-objects-input').trigger('focus')
    })

    body.on('click', '.searchable-object-card-list-nav-item', function () {
        $('#searchable-object-card-list-mobile-nav').collapse('hide')
        $('.btn-searchable-object-card-list-mobile-nav-toggle').text($(this).find('a').text().trim())
    })
})
