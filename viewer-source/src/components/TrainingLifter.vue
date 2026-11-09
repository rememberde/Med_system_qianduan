<template>
    <svg class="training-lifter" :class="{ active }" viewBox="0 0 160 160" role="img" :aria-label="active ? '训练中：双手举哑铃' : '训练结束：手持哑铃休息'">
        <ellipse cx="80" cy="150" rx="42" ry="4" fill="#d5e9e5" />
        <g fill="none" stroke="#0f8178" stroke-width="11" stroke-linecap="round" stroke-linejoin="round">
            <path d="M69 102 L63 143 M91 102 L97 143" />
            <path d="M69 50 Q80 44 91 50 L94 103 L66 103 Z" fill="#0f8178" />
            <path d="M68 55 L49 79 M92 55 L111 79" />
        </g>
        <circle cx="80" cy="28" r="16" fill="#0f8178" />
        <g class="forearm left">
            <path d="M49 79 L29 58" fill="none" stroke="#0f8178" stroke-width="10" stroke-linecap="round" />
            <g transform="translate(29 54)" fill="#26333f">
                <rect x="-22" y="-3" width="44" height="6" rx="3" />
                <rect x="-18" y="-13" width="9" height="26" rx="3" />
                <rect x="9" y="-13" width="9" height="26" rx="3" />
            </g>
            <circle cx="29" cy="58" r="5" fill="#0f8178" />
        </g>
        <g class="forearm right">
            <path d="M111 79 L131 58" fill="none" stroke="#0f8178" stroke-width="10" stroke-linecap="round" />
            <g transform="translate(131 54)" fill="#26333f">
                <rect x="-22" y="-3" width="44" height="6" rx="3" />
                <rect x="-18" y="-13" width="9" height="26" rx="3" />
                <rect x="9" y="-13" width="9" height="26" rx="3" />
            </g>
            <circle cx="131" cy="58" r="5" fill="#0f8178" />
        </g>
    </svg>
</template>

<script setup>
import { defineProps } from 'vue';
defineProps({ active: Boolean });
</script>

<style scoped>
.training-lifter { width: 120px; height: 140px; flex: 0 0 120px; overflow: visible; }
.forearm.left { transform-origin: 49px 79px; }
.forearm.right { transform-origin: 111px 79px; }
.active .forearm.left { animation: curl-left 1.6s ease-in-out infinite; }
.active .forearm.right { animation: curl-right 1.6s ease-in-out infinite; }
@keyframes curl-left { 0%, 100% { transform: rotate(-65deg); } 50% { transform: rotate(35deg); } }
@keyframes curl-right { 0%, 100% { transform: rotate(65deg); } 50% { transform: rotate(-35deg); } }
@media (prefers-reduced-motion: reduce) { .active .forearm { animation: none; } }
</style>
