(function () {
    "use strict";
    function init() {
        const input = document.querySelector('#id_produto[data-agrofit-url]');
        if (!input) return;
        const root = document.createElement("div");
        root.className = "agrofit-autocomplete";
        const status = document.createElement("div");
        status.className = "agrofit-status";
        status.setAttribute("role", "status");
        status.textContent = "Digite 3 ou mais caracteres para consultar o Agrofit ou cadastre manualmente.";
        const list = document.createElement("div");
        list.id = "agrofit-results";
        list.setAttribute("role", "listbox");
        list.hidden = true;
        root.append(status, list);
        input.insertAdjacentElement("afterend", root);
        input.setAttribute("autocomplete", "off");
        input.setAttribute("role", "combobox");
        input.setAttribute("aria-autocomplete", "list");
        input.setAttribute("aria-controls", list.id);
        input.setAttribute("aria-expanded", "false");
        let timer, controller, generation = 0, active = -1, results = [];
        const metadata = document.getElementById("id_agrofit_selection");
        const warmUrl = new URL(input.dataset.agrofitUrl, window.location.origin);
        warmUrl.searchParams.set("warmup", "1");
        fetch(warmUrl, {credentials: "same-origin", headers: {"Accept": "application/json"}})
            .catch(() => {});
        function close() {
            list.hidden = true;
            input.setAttribute("aria-expanded", "false");
            input.removeAttribute("aria-activedescendant");
            active = -1;
        }
        function cancel() {
            generation++;
            clearTimeout(timer);
            if (controller) controller.abort();
            close();
        }
        function choose(row) {
            cancel();
            input.value = row.produto;
            if (metadata) metadata.value = row.selection_token || "";
            for (const field of ["tipo", "formulacao", "unidade_medida"]) {
                const select = document.getElementById("id_" + field);
                if (select && row[field] && Array.from(select.options).some(o => o.value === row[field])) {
                    select.value = row[field];
                    select.dispatchEvent(new Event("change", {bubbles: true}));
                }
            }
            status.textContent = "Selecionado no Agrofit" +
                (row.registro_mapa ? " · Registro MAPA: " + row.registro_mapa : "") +
                ". Confira tipo, formulação e unidade antes de salvar.";
            input.focus();
        }
        function highlight(index) {
            active = index;
            Array.from(list.children).forEach((el, i) => el.setAttribute("aria-selected", String(i === active)));
            const el = list.children[active];
            input.setAttribute("aria-activedescendant", el.id);
            el.scrollIntoView({block: "nearest"});
        }
        function render(data) {
            results = data;
            list.replaceChildren();
            active = -1;
            data.forEach((row, index) => {
                const option = document.createElement("div");
                option.id = "agrofit-option-" + index;
                option.className = "agrofit-option";
                option.setAttribute("role", "option");
                option.setAttribute("aria-selected", "false");
                const title = document.createElement("strong");
                title.textContent = row.produto;
                const details = document.createElement("small");
                details.textContent = [
                    row.registro_mapa && "MAPA: " + row.registro_mapa,
                    (row.classes || []).join(", "),
                    row.formulacao_agrofit,
                    row.titular_registro,
                    (row.ingredientes || []).join(", ")
                ].filter(Boolean).join(" · ");
                option.append(title, details);
                option.addEventListener("mousedown", e => e.preventDefault());
                option.addEventListener("click", () => choose(row));
                list.append(option);
            });
            list.hidden = !data.length;
            input.setAttribute("aria-expanded", String(!!data.length));
            status.textContent = data.length ? "Selecione um produto do Agrofit." :
                "Nenhum produto encontrado. Você pode continuar o cadastro manual.";
        }
        async function search(term, version) {
            controller = new AbortController();
            status.textContent = "Consultando Agrofit...";
            try {
                const url = new URL(input.dataset.agrofitUrl, window.location.origin);
                url.searchParams.set("term", term);
                const response = await fetch(url, {signal: controller.signal, credentials: "same-origin",
                    headers: {"Accept": "application/json"}});
                const data = await response.json();
                if (version !== generation) return;
                if (!response.ok) throw new Error(data.error || "Falha na consulta.");
                if (document.activeElement !== input) return;
                render(Array.isArray(data.results) ? data.results : []);
            } catch (error) {
                if (version !== generation || error.name === "AbortError") return;
                close();
                status.textContent = "Agrofit: " + error.message + " O cadastro manual continua disponível.";
            }
        }
        function schedule() {
            cancel();
            const term = input.value.trim();
            if (term.length < 3) {
                status.textContent = "Digite 3 ou mais caracteres para consultar o Agrofit.";
                return;
            }
            const version = generation;
            timer = setTimeout(() => search(term, version), 250);
        }
        input.addEventListener("input", () => {
            if (metadata) metadata.value = "";
            schedule();
        });
        const button = document.createElement("button");
        button.type = "button";
        button.className = "button agrofit-search-button";
        button.textContent = "Consultar Agrofit";
        root.insertBefore(button, status);
        button.addEventListener("click", () => { input.focus(); schedule(); });
        input.addEventListener("keydown", e => {
            if (e.key === "Escape") { cancel(); return; }
            if (list.hidden) return;
            if (e.key === "ArrowDown" || e.key === "ArrowUp") {
                e.preventDefault();
                highlight(e.key === "ArrowDown" ? (active + 1) % results.length :
                    (active <= 0 ? results.length - 1 : active - 1));
            } else if (e.key === "Enter" && active >= 0) {
                e.preventDefault();
                choose(results[active]);
            }
        });
        input.addEventListener("blur", () => setTimeout(() => {
            if (document.activeElement !== input) cancel();
        }, 150));
    }
    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
    else init();
})();
