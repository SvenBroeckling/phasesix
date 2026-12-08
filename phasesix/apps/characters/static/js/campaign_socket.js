function escapeHtml(value) {
    const element = document.createElement("span")
    element.textContent = value ?? ""
    return element.innerHTML
}

// A roll that changes a shown value carries it (campaigns/consumers.py, _send_to_channel): an
// initiative roll the character's latest initiative. Every element with data-live="<key>" in this
// page shows the new value, data-live-show="<key>" appears (it is hidden before the first roll).
function showLiveValue(key, value) {
    document.querySelectorAll(`[data-live-show="${key}"]`).forEach((element) => {
        element.hidden = false
    })
    document.querySelectorAll(`[data-live="${key}"]`).forEach((element) => {
        element.textContent = value
        element.classList.remove("is-live-updated")
        // Restart the highlight (_sidebar.scss) for a second roll in a row.
        void element.offsetWidth
        element.classList.add("is-live-updated")
    })
}

$(function () {
    let socket = new ReconnectingWebSocket($('#room-url').text(), null, {reconnectInterval: 3000})
    let indicator = $('#dice-ws-connected')

    socket.onopen = (e) => {
        indicator.removeClass('text-warning')
            .addClass('text-primary')
            .attr('title', indicator.data('message-connected'))
    }
    socket.onerror = (e) => {
        indicator.removeClass('text-primary')
            .addClass('text-warning')
            .attr('title', indicator.data('message-disconnected'))
    }

    socket.onclose = (e) => {
        indicator.removeClass('text-primary')
            .addClass('text-warning')
            .attr('title', indicator.data('message-disconnected'))
    }

    // Inside the virtual table's fly-in the table shows the rolls: no toast and no sound here.
    const embedded = document.body.dataset.embedded === 'table'

    socket.onmessage = (e) => {
        const data = JSON.parse(e.data)
        if (data.type === 'tale_spire_roll_link') {
            // From an embedded sheet, open the link in the page, not in the iframe.
            window.top.location = data.message.url
            return
        }
        if (data.type === 'plot_item_reveal') {
            showPlayerReveal(data.message)
            return
        }
        if (data.type === 'refused') {
            // The server refused a roll or reveal of this socket; the title
            // is set as text, so the message is never parsed as HTML.
            Toast.setPlacement(TOAST_PLACEMENT.BOTTOM_LEFT)
            Toast.create({
                title: data.message,
                message: '',
                status: TOAST_STATUS.DANGER,
                timeout: 5000,
            })
            return
        }
        if (data.type !== 'dice_roll') {
            return
        } else {
            if (data.message.latest_initiative != null && data.message.character_id) {
                showLiveValue(`latest-initiative-${Number(data.message.character_id)}`, data.message.latest_initiative)
            }
            const audioElement = document.getElementById('room-audio')
            let diceLogVisible = document.querySelector("#dice-log.show")

            if (!diceLogVisible && !embedded) {
                Toast.setPlacement(TOAST_PLACEMENT.BOTTOM_LEFT)
                Toast.setMaxCount(5)
                // The toaster sets the message as HTML (the title as text): escape what players typed;
                // result_html is rendered by the server.
                Toast.create({
                    title: data.message.character,
                    message: `${escapeHtml(data.message.header)} <small class="text-muted">${escapeHtml(data.message.description)}</small><br>${data.message.result_html}`,
                    status: TOAST_STATUS.SUCCESS,
                    timeout: 5000,
                })
            }

            let diceLogEntries = document.querySelector("#dice-log-entries")
            if (diceLogEntries) {
                // Same markup as campaigns/_dice_log_entry.html
                const entry = document.createElement("article")
                entry.className = "dice-log-entry"
                const head = document.createElement("header")
                head.className = "dice-log-entry-head"
                const roller = document.createElement("span")
                roller.className = "dice-log-entry-roller"
                roller.textContent = data.message.character
                const title = document.createElement("span")
                title.className = "dice-log-entry-title"
                title.textContent = data.message.header
                head.append(roller, title)
                entry.append(head)
                entry.insertAdjacentHTML("beforeend", data.message.result_html)
                diceLogEntries.querySelector(".dice-log-empty")?.remove()
                diceLogEntries.prepend(entry)
                diceLogEntries.scrollTop = 0
            }

            if (!embedded) {
                // Browsers refuse to play before the first user gesture on the page.
                audioElement.play().catch(() => {})
            }
        }
    }

    $('body').on('click', '.dice-roll', function (e) {
        let elem = $(this)
        let data = {
            type: 'dice_roll',
            roll: elem.data('dice-roll'),
            header: elem.data('dice-header'),
            description: elem.data('dice-description'),
            character: elem.data('dice-character'),
            // data-dice-pet: the character's pet the roll is for, which rolls with its own minimum.
            pet: elem.data('dice-pet'),
            campaign: elem.data('dice-campaign'),
            foe_token: elem.data('dice-foe-token'),
            save_to: elem.data('dice-save-to'),
            // data-dice-can-crit="false": an attack mode without crits (burst fire).
            can_crit: elem.data('dice-can-crit') !== false
        }
        socket.send(JSON.stringify(data))
    })

    $('body').on('click', '.show-to-players', function () {
        const elem = $(this)
        socket.send(JSON.stringify({
            type: elem.data('show-command'),
            campaign: elem.data('show-campaign'),
            item: elem.data('show-item')
        }))
    })

    function showPlayerReveal(reveal) {
        let modalElement = document.getElementById('player-reveal-modal')
        if (!modalElement) {
            modalElement = document.createElement('div')
            modalElement.id = 'player-reveal-modal'
            modalElement.className = 'modal fade'
            modalElement.tabIndex = -1
            modalElement.setAttribute('aria-label', reveal.name)
            modalElement.setAttribute('aria-hidden', 'true')
            modalElement.innerHTML = `
                <div class="modal-dialog modal-dialog-centered modal-lg">
                    <div class="modal-content atmospheric-modal border-0 bg-transparent">
                        <img class="img-fluid rounded" style="max-height: 85vh; object-fit: contain;" alt="">
                    </div>
                </div>`
            document.body.appendChild(modalElement)
        }

        const image = modalElement.querySelector('img')
        image.src = reveal.image_url
        image.alt = reveal.name
        bootstrap.Modal.getOrCreateInstance(modalElement).show()
    }
})
