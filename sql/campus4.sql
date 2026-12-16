SET NAMES utf8mb4;

INSERT INTO department (campus_id, department_id, name)
VALUES (4, '10000000000000000000000000000004', '全科');

INSERT INTO doctor (campus_id, doctor_id, department_id, user_id, name, title)
VALUES (4, '20000000000000000000000000000004', '10000000000000000000000000000004',
        '30000000000000000000000000000007', '南院区演示医生', '主治医师');
