document.addEventListener("DOMContentLoaded", () => {
	const matches = document.querySelectorAll(".bracket-match");

	function reveal(match) {
		if (match.classList.contains("revealed")) {
			return;
		}

		match.classList.add("revealed");
		match.setAttribute("aria-expanded", "true");

		if (match.dataset.result) {
			match.setAttribute("aria-label", match.dataset.result);
		}

		const winner = Number(match.dataset.winner);
		const names = [match.dataset.player0Name, match.dataset.player1Name];
		const slots = match.querySelectorAll(".bracket-slot");
		names.forEach((name, index) => {
			if (name && slots[index]) {
				slots[index].textContent = name;
			}
		});

		let feeds = [];
		try {
			feeds = JSON.parse(match.dataset.feeds || "[]");
		} catch (error) {
			feeds = [];
		}

		if (winner === 0 || winner === 1) {
			feeds.forEach((feed) => {
				const index = feed.kind === "winner" ? winner : 1 - winner;
				const name = names[index];
				if (!name || !feed.row) {
					return;
				}
				const slot = document.querySelector(`[data-row="${feed.row}"] .bracket-slot`);
				if (slot) {
					slot.textContent = name;
				}
			});

			document
				.querySelectorAll(`.bracket-link[data-from="${match.dataset.match}"]`)
				.forEach((link) => link.classList.add("active"));
		}
	}

	matches.forEach((match) => {
		match.addEventListener("click", (event) => {
			if (event.target.closest("a")) {
				return;
			}
			reveal(match);
		});

		match.addEventListener("keydown", (event) => {
			if (event.key === "Enter" || event.key === " ") {
				event.preventDefault();
				reveal(match);
			}
		});
	});
});
