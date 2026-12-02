(function () {
    "use strict";
    function init() {
        const file = document.getElementById("id_kml_upload");
        const select = document.getElementById("id_kml_polygon");
        if (!file || !select) return;
        const fields = ["id_id_talhao", "id_id_unico"].map(id => document.getElementById(id));
        let names = [];
        let generation = 0;
        const auto = () => {
            const ids = fields.filter(Boolean).map(el => el.value.trim().toLowerCase()).filter(Boolean);
            const matches = names.filter(name => ids.includes(name.toLowerCase()));
            select.options[0].textContent = names.length === 1
                ? "Automático — " + (names[0] || "Polígono 1")
                : matches.length === 1
                    ? "Automático — " + matches[0]
                    : names.length > 1
                        ? "Selecione o polígono correto"
                        : "Identificar automaticamente";
        };
        fields.filter(Boolean).forEach(el => el.addEventListener("input", auto));
        file.addEventListener("change", async () => {
            const version = ++generation;
            names = [];
            select.replaceChildren(new Option("Identificar automaticamente", ""));
            if (!file.files.length) return;
            try {
                const raw = await file.files[0].text();
                if (generation !== version) return;
                const xml = new DOMParser().parseFromString(raw, "application/xml");
                if (xml.getElementsByTagName("parsererror").length) throw new Error("XML inválido");
                const ns = xml.documentElement.namespaceURI;
                const polygons = Array.from(xml.getElementsByTagNameNS(ns, "Polygon"));
                names = polygons.map(poly => {
                    let parent = poly.parentElement;
                    while (parent && (parent.localName !== "Placemark" || parent.namespaceURI !== ns)) parent = parent.parentElement;
                    const name = parent && Array.from(parent.children).find(el => el.localName === "name" && el.namespaceURI === ns);
                    return name ? name.textContent.trim() : "";
                });
                names.forEach((name, index) => select.add(new Option((name || "Polígono") + " (" + (index + 1) + ")", String(index))));
                auto();
            } catch (error) {
                if (generation === version) select.options[0].textContent = "Não foi possível ler o KML";
            }
        });
    }
    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
    else init();
})();
