SET NAMES utf8mb4;

CREATE TABLE user_account (
    user_id CHAR(32) PRIMARY KEY,
    username VARCHAR(40) NOT NULL UNIQUE,
    password_hash VARCHAR(255) NOT NULL,
    display_name VARCHAR(80) NOT NULL,
    role VARCHAR(20) NOT NULL,
    campus_id INT NULL,
    active BOOLEAN NOT NULL DEFAULT TRUE,
    CONSTRAINT valid_role_campus CHECK (
        role IN ('patient', 'doctor', 'campus_admin', 'super_admin')
        AND (
            (role IN ('doctor', 'campus_admin') AND campus_id IS NOT NULL AND campus_id IN (1, 2, 3, 4))
            OR (role IN ('patient', 'super_admin') AND campus_id IS NULL)
        )
    )
);

INSERT INTO department (campus_id, department_id, name)
VALUES (1, '10000000000000000000000000000001', '全科');

INSERT INTO doctor (campus_id, doctor_id, department_id, user_id, name, title)
VALUES (1, '20000000000000000000000000000001', '10000000000000000000000000000001',
        '30000000000000000000000000000001', '中心院区演示医生', '主治医师');
