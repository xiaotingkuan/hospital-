SET NAMES utf8mb4;

CREATE TABLE campus (
    campus_id INT PRIMARY KEY,
    name VARCHAR(80) NOT NULL,
    address VARCHAR(200) NOT NULL
);

CREATE TABLE department (
    campus_id INT NOT NULL,
    department_id CHAR(32) NOT NULL,
    name VARCHAR(80) NOT NULL,
    PRIMARY KEY (campus_id, department_id),
    UNIQUE (campus_id, name)
);

CREATE TABLE doctor (
    campus_id INT NOT NULL,
    doctor_id CHAR(32) NOT NULL,
    department_id CHAR(32) NOT NULL,
    user_id CHAR(32) NOT NULL,
    name VARCHAR(80) NOT NULL,
    title VARCHAR(50) NOT NULL,
    active BOOLEAN NOT NULL DEFAULT TRUE,
    PRIMARY KEY (campus_id, doctor_id),
    UNIQUE (campus_id, user_id),
    FOREIGN KEY (campus_id, department_id) REFERENCES department (campus_id, department_id)
);

CREATE TABLE schedule (
    campus_id INT NOT NULL,
    schedule_id CHAR(32) NOT NULL,
    doctor_id CHAR(32) NOT NULL,
    starts_at DATETIME NOT NULL,
    ends_at DATETIME NOT NULL,
    state VARCHAR(12) NOT NULL DEFAULT 'draft',
    capacity INT NOT NULL,
    remaining INT NOT NULL,
    PRIMARY KEY (campus_id, schedule_id),
    FOREIGN KEY (campus_id, doctor_id) REFERENCES doctor (campus_id, doctor_id),
    CONSTRAINT valid_schedule CHECK (
        capacity > 0 AND remaining BETWEEN 0 AND capacity AND ends_at > starts_at
        AND state IN ('draft', 'open', 'closed')
    ),
    INDEX doctor_time (campus_id, doctor_id, starts_at)
);

CREATE TABLE appointment (
    campus_id INT NOT NULL,
    appointment_id CHAR(32) NOT NULL,
    schedule_id CHAR(32) NOT NULL,
    patient_id CHAR(32) NOT NULL,
    status VARCHAR(12) NOT NULL DEFAULT 'booked',
    dedup_key CHAR(32) NOT NULL DEFAULT 'active',
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    cancelled_at DATETIME NULL,
    PRIMARY KEY (campus_id, appointment_id),
    UNIQUE (campus_id, schedule_id, patient_id, dedup_key),
    FOREIGN KEY (campus_id, schedule_id) REFERENCES schedule (campus_id, schedule_id),
    CONSTRAINT valid_status CHECK (status IN ('booked', 'cancelled', 'visiting', 'completed')),
    INDEX patient_history (patient_id, created_at),
    INDEX schedule_status (campus_id, schedule_id, status)
);

INSERT INTO campus (campus_id, name, address)
VALUES (1, '中心院区', '澄州市云川区安和路88号'), (2, '东院区', '澄州市东湖区景明路168号'),
       (3, '北院区', '澄州市北辰区松岭路36号'), (4, '南院区', '澄州市南溪区青禾路120号');

GRANT XA_RECOVER_ADMIN ON *.* TO 'hospital'@'%';
