const filterVariedades = plantio.map((data, i) => {
	return data.variedade__cultura__cultura;
});

const filterVariedadesDif = plantio.map((data, i) => {
	return `${data.variedade__cultura__cultura} - ${data.variedade__variedade}`;
});

const filterVar = ["Todas", ...filterVariedades];
const filterVarDif = ["Todas", ...filterVariedadesDif];

console.log('url', url?.search?.length > 0 && url.search.split("&")[1].split("=")[1].replace("_",'/'))
console.log('url', url?.search)
var app = new Vue({
	delimiters: ["[[", "]]"],
	el: "#app",
	data: {
		message: "Hello Vue!",
		ciclos: ["1", "2", "3"],
		selectedCiclo: url?.search?.length > 0 ? url.search.split("&")[0].split("=")[1] : "",
		// selecredSafra: "2024/2025",
		// selectedCiclo: '',
		// 	? url.search.split("=")[1]
		// 	: "1",
		selecredSafra: url?.search?.length > 0 ? url.search.split("&")[1].split("=")[1].replace("_",'/') : "",
		safras: ["2022/2023", "2023/2024", "2024/2025", "2025/2026", "2026/2027", "2027/2028"],
		plantio: plantio,
		colheita: colheita,
		variedades: [...new Set(filterVar)],
		variedadesDif: [...new Set(filterVarDif)],
		filteredCutulre: "Todas",
		filteredCutulreDif: "",
		selected: "",
		viewAllVareidades: false,
		excludeFarm: [],
		selectedFazendas: [],

		plantioRaw: plantio,
  		colheitaRaw: colheita,
		style: {
			color: "whitesmoke",
			backgroundColor: "blue"
		},
		styleTitle: {
			color: "whitesmoke",
			backgroundColor: "blue",
			borderRadius: '12px'
		},
		imageField: "soy",
		disabledBtn: true,
	},
	methods: {
		navGo() {
			console.log("gogogo");
			window.location = this.customUrl;
		},
		resetPlantio() {
			this.excludeFarm = [];
			// se ainda usa this.plantio em algum lugar, reponha-o da fonte:
			this.plantio = this.plantioRaw.slice();
			this.colheita = this.colheitaRaw.slice();
		},
		viewVaris() {
			console.log("Working");
			console.log(this.getFilteredChildren("Cervo"));
			this.viewAllVareidades = !this.viewAllVareidades;
		},
		greet: function (name) {
			console.log("Hello from " + name + "!");
		},
		customIcon(cultura) {
			if (cultura === "Soja") {
				return "/static/images/icons/soy.png";
			}
			if (cultura === "Feijão") {
				return "/static/images/icons/beans2.png";
			}
			if (cultura === "Arroz") {
				return "/static/images/icons/rice.png";
			}
			if (cultura === "Algodão") {
				return "/static/images/icons/cotton.png";
			}
			if (cultura === "Milho") {
				return "/static/images/icons/corn.png";
			}
		},
		getFilteredChildren(filter) {
			console.log(filter);
			console.log(this.filteredArrayByVariedade);
			return "teste 1 ";
		},
		getwidth(size) {
			return `width: ${size}% ; background-color: yellow`;
		},
		getClass(size) {
			if (size < 25) {
				return "progress-bar bg-warning";
			}
			if (size < 80) {
				return "progress-bar bg-info";
			}
			return "progress-bar bg-success";
		}
	},
	watch: {
		selectedCiclo (){
			if(this.selectedCiclo.length > 0 && this.selecredSafra.length > 0){
				this.disabledBtn = false
				console.log('selected Ciclo cicko: ', this.selectedCiclo);
				console.log('selected safra safra: ', this.selecredSafra);
			} else {
				this.disabledBtn = true
			}
		},
		selecredSafra (){
			if(this.selectedCiclo.length > 0 && this.selecredSafra.length > 0){
				console.log('selected Ciclo: ', this.selectedCiclo);
				console.log('selected safra: ', this.selecredSafra);
				this.disabledBtn = false
			} else {
				this.disabledBtn = true
			}
		},
		excludeFarm() {
			if (this.excludeFarm.length > 0) {
				this.excludeFarm.map((data) => {
					console.log("excluiir a fazenda", data);
				});
			}
		},
		filteredCutulre() {
			if (this.filteredCutulre === "Todas") {
				this.style.backgroundColor = "blue";
			}
			if (this.filteredCutulre === "Soja") {
				this.style.backgroundColor = "green";
			}
			if (this.filteredCutulre === "Feijão") {
				this.style.backgroundColor = "rgb(119,63,27)";
			}
			if (this.filteredCutulre === "Arroz") {
				this.style.backgroundColor = "rgb(214, 220, 38)";
			}
			if (this.filteredCutulre === "Todas") {
				this.filteredCutulreDif = "";
			} else {
				console.log(
					"thisvar",
					this.variedadesDif
						.filter((data) =>
							data.includes(this.filteredCutulre)
						)[0]
						.split("-")[1]
						.trim()
				);
				this.filteredCutulreDif = this.variedadesDif
					.filter((data) => data.includes(this.filteredCutulre))[0]
					.split("-")[1]
					.trim();
			}
		},
	},
	computed: {
		
		customUrl() {
			return `/admin/diamante/plantiodetailplantio/?ciclo=${this.selectedCiclo}&safra=${this.selecredSafra.replace('/','_')}`;
		},
		fazendasDisponiveis() {
			const grupos = new Map();
			this.plantioRaw.forEach(d => {
				const fazenda = d.talhao__fazenda__fazenda__nome;
				if (!fazenda) return;
				if (!grupos.has(fazenda)) grupos.set(fazenda, new Set());
				grupos.get(fazenda).add(d.talhao__fazenda__nome);
			});
			return Array.from(grupos, ([nome, projetos]) => ({ nome, total: projetos.size }))
				.sort((a, b) => a.nome.localeCompare(b.nome, "pt-BR"));
		},
		plantioPorFazenda() {
			const fazendas = new Set(this.selectedFazendas);
			const excluidos = new Set(this.excludeFarm);
			return this.plantioRaw.filter(d =>
				(!fazendas.size || fazendas.has(d.talhao__fazenda__fazenda__nome)) &&
				!excluidos.has(d.talhao__fazenda__nome)
			);
		},
		onlyFarmWhitoutVariedade() {
			const names = this.plantioRaw.map(d => d.talhao__fazenda__nome);
			return [...new Set(names)]; // todas as fazendas sempre disponíveis
		},
		onlyFarm() {
			return Object.keys(this.filteredArray);
		},
		titleAcomp() {
			if (this.filteredCutulreDif) {
				return this.filteredCutulreDif;
			}

			if (this.filteredCutulre !== "Todas") {
				return this.filteredCutulre;
			}

			return " ";
		},
		// filteredArray() {
		// 	let filtPlantio = [];
		// 	if (this.excludeFarm.length > 0) {
		// 		this.plantio = this.plantio.filter(
		// 			(data) =>
		// 				!this.excludeFarm.includes(data.talhao__fazenda__nome)
		// 		);
		// 	}
		// 	if (this.filteredCutulreDif) {
		// 		filtPlantio = this.plantio.filter(
		// 			(data) =>
		// 				data.variedade__variedade ===
		// 				this.filteredCutulreDif.trim()
		// 		);
		// 	} else {
		// 		filtPlantio = this.plantio;
		// 	}
		// 	const newDict = filtPlantio
		// 		.filter((data) =>
		// 			this.filteredCutulre == "Todas"
		// 				? data.variedade__cultura__cultura !== "nenhuma"
		// 				: data.variedade__cultura__cultura ===
		// 				  this.filteredCutulre
		// 		)
		// 		.reduce((acc, curr) => {
		// 			const newObj =
		// 				curr.talhao__fazenda__nome +
		// 				"|" +
		// 				curr.variedade__cultura__cultura;
		// 			if (!acc[newObj]) {
		// 				acc[newObj] = {
		// 					variedade: curr.variedade__cultura__cultura,
		// 					areaTotal: Number(curr.area_total),
		// 					areaPlantada: +curr.area_plantada,
		// 					saldoPlantio:
		// 						Number(curr.area_total) -
		// 						Number(curr.area_plantada)
		// 				};
		// 			} else {
		// 				acc[newObj]["areaTotal"] += Number(curr.area_total);
		// 				acc[newObj]["areaPlantada"] += +curr.area_plantada;
		// 				acc[newObj]["saldoPlantio"] +=
		// 					Number(curr.area_total) -
		// 					Number(curr.area_plantada);
		// 			}
		// 			return acc;
		// 		}, {});

		// 	let filtColheita = [];
		// 	if (this.filteredCutulreDif) {
		// 		filtColheita = this.colheita.filter(
		// 			(data) =>
		// 				data.plantio__variedade__variedade ===
		// 				this.filteredCutulreDif.trim()
		// 		);
		// 	} else {
		// 		filtColheita = this.colheita;
		// 	}

		// 	// for (let i = 0; i < filtColheita.length; i++) {
		// 	// 	const nameDict =
		// 	// 		`${filtColheita[i]["plantio__talhao__fazenda__nome"]}` +
		// 	// 		"|" +
		// 	// 		`${filtColheita[i]["plantio__variedade__cultura__cultura"]}`;

		// 	// 	if (newDict[nameDict]) {
		// 	// 		if (newDict[nameDict]["pesoColhido"] > 0) {
		// 	// 			newDict[nameDict]["pesoColhido"] += Number(
		// 	// 				filtColheita[i].peso_scs
		// 	// 			);
		// 	// 			newDict[nameDict]["produtividade"] =
		// 	// 				newDict[nameDict]["pesoColhido"] /
		// 	// 				Number(newDict[nameDict]["areaColheita"]);
		// 	// 		} else {
		// 	// 			newDict[nameDict]["pesoColhido"] = Number(
		// 	// 				filtColheita[i].peso_scs
		// 	// 			);
		// 	// 			newDict[nameDict]["produtividade"] =
		// 	// 				Number(filtColheita[i].peso_scs) /
		// 	// 				Number(newDict[nameDict]["areaColheita"]);
		// 	// 		}
		// 	// 	}
		// 	// }
		// 	return newDict;
		// },
		filteredArray() {
			let base = this.plantioPorFazenda;

			// aplica filtro de variedade, se existir
			if (this.filteredCutulreDif) {
			const alvo = this.filteredCutulreDif.trim();
			base = base.filter(d => d.variedade__variedade === alvo);
			}

			// segue seu reduce original
			const newDict = base
			.filter(d =>
				this.filteredCutulre == "Todas"
				? d.variedade__cultura__cultura !== "nenhuma"
				: d.variedade__cultura__cultura === this.filteredCutulre
			)
			.reduce((acc, curr) => {
				const key = `${curr.talhao__fazenda__nome}|${curr.variedade__cultura__cultura}`;
				if (!acc[key]) {
				acc[key] = {
					variedade: curr.variedade__cultura__cultura,
					areaTotal: Number(curr.area_total),
					areaPlantada: +curr.area_plantada,
					saldoPlantio: Number(curr.area_total) - Number(curr.area_plantada),
				};
				} else {
				acc[key].areaTotal += Number(curr.area_total);
				acc[key].areaPlantada += +curr.area_plantada;
				acc[key].saldoPlantio += Number(curr.area_total) - Number(curr.area_plantada);
				}
				return acc;
			}, {});
			return newDict;
		},
		filteredArrayByVariedade() {
			let filtPlantio = [];
			if (this.filteredCutulreDif) {
				filtPlantio = this.plantioPorFazenda.filter(
					(data) =>
						data.variedade__variedade ===
						this.filteredCutulreDif.trim()
				);
			} else {
				filtPlantio = this.plantioPorFazenda;
			}
			const newDict = filtPlantio
				.filter((data) =>
					this.filteredCutulre == "Todas"
						? data.variedade__cultura__cultura !== "nenhuma"
						: data.variedade__cultura__cultura ===
						  this.filteredCutulre
				)
				.reduce((acc, curr) => {
					const newObj =
						curr.talhao__fazenda__nome +
						"|" +
						curr.variedade__cultura__cultura +
						"|" +
						curr.variedade__variedade;
					if (!acc[newObj]) {
						acc[newObj] = {
							cultura: curr.variedade__cultura__cultura,
							variedade: curr.variedade__variedade,
							areaTotal: Number(curr.area_total),
							areaPlantada: Number(curr.area_plantada),
							saldoPlantio:
								Number(curr.area_total) -
								Number(curr.area_plantada)
						};
					} else {
						acc[newObj]["areaTotal"] += Number(curr.area_total);
						acc[newObj]["areaPlantada"] += Number(
							curr.area_plantada
						);
						acc[newObj]["saldoPlantio"] +=
							Number(curr.area_total) -
							Number(curr.area_plantada);
					}
					return acc;
				}, {});

			let filtColheita = [];
			if (this.filteredCutulreDif) {
				filtColheita = this.colheita.filter(
					(data) =>
						data.plantio__variedade__variedade ===
						this.filteredCutulreDif.trim()
				);
			} else {
				filtColheita = this.colheita;
			}

			return newDict;
		},
		newTotals() {
			return Object.values(this.filteredArray).reduce((total, row) => {
				total.areaTotal += row.areaTotal;
				total.areaPlantada += row.areaPlantada;
				total.saldoPlantio += row.saldoPlantio;
				return total;
			}, { areaTotal: 0, areaPlantada: 0, saldoPlantio: 0 });
		},
		progressoTotal() {
			return this.newTotals.areaTotal > 0
				? this.newTotals.areaPlantada / this.newTotals.areaTotal * 100
				: 0;
		},
		filterVariedadesDif() {
			var filteVar =
				this.filteredCutulre === "Todas"
					? this.variedadesDif
					: this.variedadesDif.filter((data) =>
							data.includes(this.filteredCutulre)
					  );
			return filteVar.map((data) => data.split("-")[1]);
		}
	}
});
