-- 初始化只建缺少的表，重复运行不清空台账。
CREATE TABLE IF NOT EXISTS users (
    id INT PRIMARY KEY AUTO_INCREMENT,
    username VARCHAR(40) NOT NULL UNIQUE,
    password_hash VARCHAR(255) NOT NULL,
    role ENUM('admin','user') NOT NULL,
    login_version INT NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS assets (
    id INT PRIMARY KEY AUTO_INCREMENT,
    asset_no VARCHAR(40) NOT NULL UNIQUE,
    name VARCHAR(80) NOT NULL,
    kind VARCHAR(40) NOT NULL,
    ip VARCHAR(45) NOT NULL DEFAULT '',
    room VARCHAR(40) NOT NULL DEFAULT '',
    seat VARCHAR(20) NOT NULL DEFAULT '',
    importance ENUM('一般','重要','核心') NOT NULL,
    contact TEXT NOT NULL,
    status ENUM('在线','离线','异常','未知') NOT NULL DEFAULT '未知',
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    deleted_at DATETIME,
    INDEX (room,seat)
);

CREATE TABLE IF NOT EXISTS status_history (
    id INT PRIMARY KEY AUTO_INCREMENT,
    asset_id INT NOT NULL,
    status VARCHAR(8) NOT NULL,
    reason VARCHAR(160) NOT NULL,
    checked_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (asset_id) REFERENCES assets(id),
    INDEX (asset_id,checked_at)
);

-- 每一行是一组记录的版本。只有审核通过的才算正式数据。
CREATE TABLE IF NOT EXISTS dns_changes (
    id INT PRIMARY KEY AUTO_INCREMENT,
    asset_id INT NOT NULL,
    domain VARCHAR(253) NOT NULL,
    rr_type VARCHAR(8) NOT NULL,
    old_values TEXT NOT NULL,
    new_values TEXT NOT NULL,
    source VARCHAR(80) NOT NULL,
    state ENUM('待审核','已通过','已驳回','已过期') DEFAULT '待审核',
    submitted_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    reviewer VARCHAR(40),
    reviewed_at DATETIME,
    FOREIGN KEY (asset_id) REFERENCES assets(id),
    INDEX (asset_id, domain, rr_type, state)
);

CREATE TABLE IF NOT EXISTS services (
    asset_id INT NOT NULL,
    protocol ENUM('TCP','UDP') NOT NULL,
    port INT NOT NULL CHECK (port BETWEEN 1 AND 65535),
    service VARCHAR(64) NOT NULL,
    expected VARCHAR(64) NOT NULL,
    result VARCHAR(12) NOT NULL,
    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY(asset_id, protocol, port),
    FOREIGN KEY (asset_id) REFERENCES assets(id)
);

CREATE TABLE IF NOT EXISTS web_history (
    id INT PRIMARY KEY AUTO_INCREMENT,
    asset_id INT NOT NULL,
    site VARCHAR(253) NOT NULL,
    detected VARCHAR(512) NOT NULL,
    confirmed VARCHAR(160) NOT NULL,
    result VARCHAR(12) NOT NULL,
    operator VARCHAR(40) NOT NULL,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (asset_id) REFERENCES assets(id)
);

CREATE TABLE IF NOT EXISTS alerts (
    id INT PRIMARY KEY AUTO_INCREMENT,
    asset_id INT NOT NULL,
    category VARCHAR(40) NOT NULL,
    severity VARCHAR(8) NOT NULL,
    message VARCHAR(255) NOT NULL,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    closed_at DATETIME,
    closed_by VARCHAR(40),
    FOREIGN KEY (asset_id) REFERENCES assets(id)
);

CREATE TABLE IF NOT EXISTS diagnostics (
    id INT PRIMARY KEY AUTO_INCREMENT,
    checked_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    report MEDIUMTEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS operation_logs (
    id INT PRIMARY KEY AUTO_INCREMENT,
    username VARCHAR(40) NOT NULL,
    action VARCHAR(120) NOT NULL,
    result INT NOT NULL,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
);

-- 信息收集与网络工具历史记录
CREATE TABLE IF NOT EXISTS scan_tasks (
    id INT PRIMARY KEY AUTO_INCREMENT,
    task_type ENUM('host','port','subdomain','web','nettool') NOT NULL,
    target VARCHAR(255) NOT NULL,
    params TEXT NOT NULL,
    summary VARCHAR(255) NOT NULL,
    result MEDIUMTEXT NOT NULL,
    operator VARCHAR(40) NOT NULL,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    INDEX (task_type, created_at)
);

-- OpenAI 兼容大模型配置（单行持久化，id 固定为 1）
CREATE TABLE IF NOT EXISTS ai_config (
    id INT PRIMARY KEY,
    base_url VARCHAR(255) NOT NULL DEFAULT '',
    api_key TEXT NOT NULL,
    model VARCHAR(120) NOT NULL DEFAULT '',
    temperature DECIMAL(3,2) NOT NULL DEFAULT 0.30,
    timeout_sec INT NOT NULL DEFAULT 60,
    updated_by VARCHAR(40) NOT NULL DEFAULT '',
    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
);

-- AI 报告历史
CREATE TABLE IF NOT EXISTS ai_reports (
    id INT PRIMARY KEY AUTO_INCREMENT,
    kind VARCHAR(40) NOT NULL,
    title VARCHAR(160) NOT NULL,
    model VARCHAR(120) NOT NULL DEFAULT '',
    prompt_summary VARCHAR(255) NOT NULL DEFAULT '',
    content MEDIUMTEXT NOT NULL,
    operator VARCHAR(40) NOT NULL,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    INDEX (kind, created_at)
);

-- 系统通用键值配置（自动巡检周期、上次巡检结果等）
CREATE TABLE IF NOT EXISTS system_settings (
    k VARCHAR(64) PRIMARY KEY,
    v TEXT NOT NULL,
    updated_by VARCHAR(40) NOT NULL DEFAULT '',
    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
);
