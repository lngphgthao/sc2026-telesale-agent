"use client";

import { useEffect, useRef } from "react";

/**
 * A soft light that trails the mouse, between the aurora canvas and the page content.
 * Off for touch screens and for reduced motion; it never takes pointer events.
 */
export function CursorGlow() {
	const ref = useRef<HTMLDivElement>(null);

	useEffect(() => {
		const el = ref.current;
		if (!el) return;
		const fine = window.matchMedia("(pointer: fine)");
		const still = window.matchMedia("(prefers-reduced-motion: reduce)");
		if (!fine.matches || still.matches) return;

		let x = window.innerWidth / 2;
		let y = window.innerHeight / 3;
		let targetX = x;
		let targetY = y;
		let frame = 0;
		const tick = () => {
			// Ease towards the pointer: close enough to move with it, just softening jumps.
			x += (targetX - x) * 0.5;
			y += (targetY - y) * 0.5;
			el.style.transform = `translate3d(${x}px, ${y}px, 0)`;
			frame = Math.abs(targetX - x) + Math.abs(targetY - y) > 0.5 ? requestAnimationFrame(tick) : 0;
		};
		const move = (event: PointerEvent) => {
			targetX = event.clientX;
			targetY = event.clientY;
			el.style.opacity = "1";
			if (!frame) frame = requestAnimationFrame(tick);
		};
		const hide = () => {
			el.style.opacity = "0";
		};
		window.addEventListener("pointermove", move, { passive: true });
		document.documentElement.addEventListener("pointerleave", hide);
		return () => {
			cancelAnimationFrame(frame);
			window.removeEventListener("pointermove", move);
			document.documentElement.removeEventListener("pointerleave", hide);
		};
	}, []);

	return (
		<div
			ref={ref}
			aria-hidden="true"
			className="pointer-events-none fixed top-0 left-0 z-[-1] -mt-[120px] -ml-[120px] size-[240px] rounded-full opacity-0 transition-opacity duration-500 [background:radial-gradient(circle,var(--glow-a)_0%,var(--glow-b)_42%,transparent_70%)]"
		/>
	);
}
