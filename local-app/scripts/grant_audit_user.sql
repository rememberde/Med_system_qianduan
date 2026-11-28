-- =============================================================================
-- 审计与查询统计：应用受限账号创建 + 授权（方案 §6.2）
--
-- 用途：把应用的数据库账号从 root 换成 qptiff_app，从账号层面阻止改删审计记录。
--       root 有 SUPER，一句 DROP TRIGGER 就能绕过所有触发器，所以账号分离是
--       防篡改真正有效的那一层，不能省略。
--
-- 执行顺序（首次部署必须按此顺序，否则应用起不来）：
--   1) 用 root 保持 DB_APP_USER/DB_APP_PASSWORD 为空，先启动一次应用
--      -> ensure_audit_schema() 需要 CREATE/ALTER/TRIGGER 权限来建表建触发器
--   2) 执行本脚本创建受限账号
--   3) .env 填 DB_APP_USER / DB_APP_PASSWORD，重建 flask-app
--
-- 执行示例（把 __APP_PASSWORD__ 换成实际密码）：
--   docker exec -i mysql mysql -uroot -p"$DB_PASSWORD" \
--     < scripts/grant_audit_user.sql
--
-- 注意：MySQL 8 开启 binlog 时需要 SUPER 或 log_bin_trust_function_creators=1
--       才能建触发器。qptiff_app 故意不授 SUPER/TRIGGER，触发器由运维用 root 维护。
-- =============================================================================

CREATE USER IF NOT EXISTS 'qptiff_app'@'%' IDENTIFIED BY '__APP_PASSWORD__';
ALTER USER 'qptiff_app'@'%' IDENTIFIED BY '__APP_PASSWORD__';

-- 业务表：正常读写
GRANT SELECT, INSERT, UPDATE, DELETE ON cell.admin_table TO 'qptiff_app'@'%';
GRANT SELECT, INSERT, UPDATE, DELETE ON cell.await_role_table TO 'qptiff_app'@'%';
GRANT SELECT, INSERT, UPDATE, DELETE ON cell.await_table TO 'qptiff_app'@'%';
GRANT SELECT, INSERT, UPDATE, DELETE ON cell.coordinate_polygons_table TO 'qptiff_app'@'%';
GRANT SELECT, INSERT, UPDATE, DELETE ON cell.coordinate_table TO 'qptiff_app'@'%';
GRANT SELECT, INSERT, UPDATE, DELETE ON cell.info_polygons_table TO 'qptiff_app'@'%';
GRANT SELECT, INSERT, UPDATE, DELETE ON cell.info_rect_table TO 'qptiff_app'@'%';
GRANT SELECT, INSERT, UPDATE, DELETE ON cell.info_table TO 'qptiff_app'@'%';
GRANT SELECT, INSERT, UPDATE, DELETE ON cell.mask_table TO 'qptiff_app'@'%';
GRANT SELECT, INSERT, UPDATE, DELETE ON cell.picture_table TO 'qptiff_app'@'%';
GRANT SELECT, INSERT, UPDATE, DELETE ON cell.qptiff_await_table TO 'qptiff_app'@'%';
GRANT SELECT, INSERT, UPDATE, DELETE ON cell.qptiff_notification_table TO 'qptiff_app'@'%';
GRANT SELECT, INSERT, UPDATE, DELETE ON cell.qptiff_user_table TO 'qptiff_app'@'%';
GRANT SELECT, INSERT, UPDATE, DELETE ON cell.qptiff_workflow_case_table TO 'qptiff_app'@'%';
GRANT SELECT, INSERT, UPDATE, DELETE ON cell.role_table TO 'qptiff_app'@'%';
GRANT SELECT, INSERT, UPDATE, DELETE ON cell.user_role_table TO 'qptiff_app'@'%';
GRANT SELECT, INSERT, UPDATE, DELETE ON cell.user_table TO 'qptiff_app'@'%';
GRANT SELECT, INSERT, UPDATE, DELETE ON cell.yolo_polygons_table TO 'qptiff_app'@'%';
GRANT SELECT, INSERT, UPDATE, DELETE ON cell.yolo_rect_table TO 'qptiff_app'@'%';

-- 审计只追加表：只能写和读，不能改删
GRANT SELECT, INSERT ON cell.qptiff_audit_log TO 'qptiff_app'@'%';
GRANT SELECT, INSERT ON cell.qptiff_case_time_event TO 'qptiff_app'@'%';
GRANT SELECT, INSERT ON cell.qptiff_report_archive TO 'qptiff_app'@'%';

-- 快照与物化统计：一次写入，只读
GRANT SELECT, INSERT ON cell.qptiff_annotation_snapshot TO 'qptiff_app'@'%';
GRANT SELECT, INSERT ON cell.qptiff_case_region_stat TO 'qptiff_app'@'%';

FLUSH PRIVILEGES;
