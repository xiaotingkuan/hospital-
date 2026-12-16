SET NAMES utf8mb4;

INSERT INTO department (campus_id, department_id, name)
VALUES (2, '10000000000000000000000000000002', '全科');

INSERT INTO doctor (campus_id, doctor_id, department_id, user_id, name, title)
VALUES (2, '20000000000000000000000000000002', '10000000000000000000000000000002',
        '30000000000000000000000000000002', '东院区演示医生', '主治医师');
