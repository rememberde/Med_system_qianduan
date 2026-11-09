<template>
    <el-menu
        :default-active="activeIndex"
        class="viewer-nav"
        mode="horizontal"
        :ellipsis="false"
        @select="handleSelect"
    >
        <div class="brand">
            <span class="brand-mark" aria-hidden="true" />
            <span class="brand-text">Qptiff 查看器</span>
        </div>
        <el-menu-item index="0">
            <el-icon><HomeFilled /></el-icon>首页
        </el-menu-item>
        <li
            v-if="notifications.length"
            class="nav-bell-item"
            @click.stop="toggleNotifPanel"
        >
            <button
                type="button"
                class="nav-bell-btn"
                :aria-expanded="notifPanelOpen ? 'true' : 'false'"
                aria-label="消息通知"
                title="消息通知"
            >
                <el-icon><Bell /></el-icon>
                <span v-if="unreadCount > 0" class="nav-bell-badge">
                    {{ unreadCount > 99 ? '99+' : unreadCount }}
                </span>
            </button>
            <div
                v-show="notifPanelOpen"
                class="nav-bell-panel"
                role="dialog"
                aria-label="消息通知"
            >
                <div class="nav-bell-panel__head">
                    <strong>消息通知 ({{ notifications.length }})</strong>
                    <button
                        type="button"
                        class="nav-bell-mark-all"
                        :disabled="unreadCount === 0"
                        @click.stop="markAllRead"
                    >
                        全部标为已读
                    </button>
                </div>
                <div class="nav-bell-list">
                    <div
                        v-for="item in notifications"
                        :key="item.notification_id"
                        class="nav-bell-item-card"
                        :class="{ 'is-unread': !item.is_read }"
                        @click.stop="markOneRead(item)"
                    >
                        <div
                            class="nav-bell-item-card__title"
                            :class="{ 'is-rejected': item.type === 'rejected' }"
                        >
                            {{ item.title }}
                        </div>
                        <div class="nav-bell-item-card__msg">
                            {{ item.message }}
                        </div>
                        <div
                            v-if="item.type === 'rejected'"
                            class="nav-bell-item-card__tip"
                        >
                            请先「读取标注」，修正后再次「转交审核」。
                        </div>
                        <div class="nav-bell-item-card__time">
                            {{ formatTime(item.created_at) }}
                        </div>
                    </div>
                </div>
            </div>
        </li>
        <el-menu-item index="1">
            <el-icon><InfoFilled /></el-icon>关于
        </el-menu-item>
        <el-sub-menu index="2">
            <template #title>
                <el-icon><UserFilled /></el-icon>用户
            </template>
            <el-menu-item index="2-1">退出</el-menu-item>
        </el-sub-menu>
    </el-menu>
</template>

<script>
import { Bell, HomeFilled, InfoFilled, UserFilled } from '@element-plus/icons-vue';

export default {
    name: 'NavBar',
    components: {
        Bell,
        HomeFilled,
        InfoFilled,
        UserFilled,
    },
    data() {
        return {
            activeIndex: '0',
            notifications: [],
            notifPanelOpen: false,
        };
    },
    computed: {
        unreadCount() {
            return this.notifications.filter((item) => !item.is_read).length;
        },
    },
    mounted() {
        this.loadNotifications();
        document.addEventListener('click', this.onDocumentClick);
    },
    beforeUnmount() {
        document.removeEventListener('click', this.onDocumentClick);
    },
    methods: {
        onDocumentClick(event) {
            if (!this.notifPanelOpen) return;
            const root = this.$el?.querySelector?.('.nav-bell-item');
            if (root && !root.contains(event.target)) {
                this.notifPanelOpen = false;
            }
        },
        toggleNotifPanel() {
            this.notifPanelOpen = !this.notifPanelOpen;
            if (this.notifPanelOpen) {
                this.loadNotifications();
            }
        },
        formatTime(value) {
            if (!value) return '';
            const raw = String(value).trim();
            const iso = /(?:Z|[+-]\d{2}:?\d{2})$/i.test(raw) ? raw : `${raw}Z`;
            const date = new Date(iso);
            if (Number.isNaN(date.getTime())) return '';
            return date.toLocaleString('zh-CN', {
                timeZone: 'Asia/Shanghai',
                hour12: false,
            });
        },
        async loadNotifications() {
            try {
                const response = await fetch(
                    '/api/qptiff_workflow/notifications',
                    { credentials: 'same-origin' }
                );
                if (!response.ok) return;
                const data = await response.json();
                this.notifications = data.notifications || [];
            } catch (error) {
                console.warn('读取消息通知失败:', error);
            }
        },
        async markAllRead() {
            if (!this.unreadCount) return;
            try {
                const response = await fetch(
                    '/api/qptiff_workflow/notifications/read_all',
                    {
                        method: 'POST',
                        credentials: 'same-origin',
                        headers: { 'Content-Type': 'application/json' },
                        body: '{}',
                    }
                );
                if (!response.ok) return;
                this.notifications = this.notifications.map((item) => ({
                    ...item,
                    is_read: true,
                }));
            } catch (error) {
                console.warn('标记全部已读失败:', error);
            }
        },
        async markOneRead(item) {
            if (!item) return;
            if (!item.is_read) {
                try {
                    const response = await fetch(
                        `/api/qptiff_workflow/notifications/${encodeURIComponent(item.notification_id)}/read`,
                        {
                            method: 'POST',
                            credentials: 'same-origin',
                            headers: { 'Content-Type': 'application/json' },
                            body: '{}',
                        }
                    );
                    if (response.ok) item.is_read = true;
                } catch (error) {
                    console.warn('标记已读失败:', error);
                }
            }
            // 与工作台一致：点击消息可跳到对应病例查看器
            if (item.case_id) {
                const currentCaseId = new URLSearchParams(
                    window.location.search
                ).get('case_id');
                if (String(currentCaseId) !== String(item.case_id)) {
                    window.location.assign(
                        `/qptiff_workflow/viewer/?case_id=${encodeURIComponent(item.case_id)}`
                    );
                }
            }
        },
        handleSelect(key) {
            if (key === '0') {
                window.location.href = '/qptiff_workflow/';
            } else if (key === '2-1') {
                fetch('/api/qptiff_workflow/logout', {
                    method: 'POST',
                    credentials: 'same-origin',
                })
                    .then(() => {
                        window.location.href = '/qptiff_workflow/';
                    })
                    .catch(() => {
                        window.location.href = '/qptiff_workflow/';
                    });
            }
        },
    },
};
</script>

<style scoped>
.viewer-nav {
    --el-menu-bg-color: transparent;
    --el-menu-text-color: rgba(243, 246, 247, 0.88);
    --el-menu-hover-text-color: #ffffff;
    --el-menu-active-color: #ffffff;
    --el-menu-hover-bg-color: rgba(15, 118, 110, 0.35);
    --el-menu-horizontal-height: 52px;
    height: 100%;
    width: 100%;
    border-bottom: none !important;
    background: transparent;
    display: flex;
    align-items: center;
    padding: 0 12px 0 16px;
}

.brand {
    display: flex;
    align-items: center;
    gap: 10px;
    margin-right: auto;
    padding-right: 12px;
    user-select: none;
}

.brand-mark {
    width: 10px;
    height: 10px;
    border-radius: 999px;
    background: var(--viewer-accent);
    box-shadow: 0 0 0 4px rgba(15, 118, 110, 0.22);
}

.brand-text {
    color: var(--viewer-header-text);
    font-size: 15px;
    font-weight: 600;
    letter-spacing: 0.02em;
}

.viewer-nav :deep(.el-menu-item),
.viewer-nav :deep(.el-sub-menu__title) {
    border-bottom: none !important;
    font-weight: 500;
}

.viewer-nav :deep(.el-menu-item.is-active) {
    background: rgba(15, 118, 110, 0.28) !important;
    border-radius: 8px;
}

.nav-bell-item {
    position: relative;
    list-style: none;
    display: inline-flex;
    align-items: center;
    height: var(--el-menu-horizontal-height);
    margin: 0 4px;
    padding: 0 10px;
}

.nav-bell-btn {
    position: relative;
    width: 36px;
    height: 36px;
    border: none;
    border-radius: 8px;
    background: transparent;
    color: rgba(243, 246, 247, 0.92);
    cursor: pointer;
    display: inline-flex;
    align-items: center;
    justify-content: center;
}

.nav-bell-btn:hover {
    background: rgba(15, 118, 110, 0.35);
    color: #ffffff;
}

.nav-bell-badge {
    position: absolute;
    top: 2px;
    right: 2px;
    min-width: 15px;
    height: 15px;
    padding: 0 4px;
    border-radius: 999px;
    background: #e11d48;
    color: #fff;
    font-size: 10px;
    font-weight: 700;
    line-height: 15px;
    text-align: center;
}

.nav-bell-panel {
    position: absolute;
    top: calc(100% - 2px);
    left: 50%;
    transform: translateX(-50%);
    width: min(340px, calc(100vw - 24px));
    padding: 12px;
    border-radius: 12px;
    border: 1px solid #d7e2e6;
    background: #ffffff;
    color: #1f2a30;
    box-shadow: 0 16px 40px rgba(15, 23, 28, 0.18);
    z-index: 30;
    text-align: left;
    font-size: 13px;
}

.nav-bell-panel__head {
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 8px;
    margin-bottom: 8px;
    padding-bottom: 6px;
    border-bottom: 1px solid #d7e2e6;
    color: #1f2a30;
    font-weight: 700;
}

.nav-bell-mark-all {
    border: none;
    background: none;
    color: #0f766e;
    font-size: 12px;
    font-weight: 600;
    cursor: pointer;
    padding: 0;
}

.nav-bell-mark-all:hover:not(:disabled) {
    text-decoration: underline;
}

.nav-bell-mark-all:disabled {
    color: #94a3b8;
    cursor: default;
}

.nav-bell-list {
    max-height: 280px;
    overflow-y: auto;
    display: flex;
    flex-direction: column;
    gap: 8px;
}

.nav-bell-item-card {
    padding: 8px 10px;
    border-radius: 8px;
    background: #f3f6f7;
    border: 1px solid #d7e2e6;
    cursor: pointer;
}

.nav-bell-item-card.is-unread {
    background: #ccfbf1;
    border-color: #0f766e;
}

.nav-bell-item-card__title {
    font-weight: 700;
    color: #1f2a30;
    line-height: 1.4;
}

.nav-bell-item-card__title.is-rejected {
    color: #e11d48;
}

.nav-bell-item-card__msg {
    margin-top: 2px;
    color: #5b6b73;
    font-size: 12px;
    line-height: 1.4;
}

.nav-bell-item-card__tip {
    margin-top: 6px;
    color: #5b6b73;
    font-size: 12px;
    line-height: 1.4;
}

.nav-bell-item-card__time {
    margin-top: 4px;
    color: #5b6b73;
    font-size: 11px;
    text-align: right;
}
</style>
